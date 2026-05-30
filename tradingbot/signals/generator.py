"""Generate tradeable signals from multi-timeframe analysis.

A signal carries direction, entry, stop-loss, take-profit, execution type
(instant/limit/stop), an invalidation level, risk:reward and a narrative
explaining *why* the trade exists and *when* it is wrong.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tradingbot.analysis.engine import AnalysisResult
from tradingbot.config import Settings, get_settings
from tradingbot.db.database import session_scope
from tradingbot.db.repository import save_signal
from tradingbot.logging_config import get_logger

logger = get_logger(__name__)

# Preference order for the timeframe used to time entries.
ENTRY_TF_PREFERENCE = ["M15", "M5", "M30", "H1", "M1", "H4"]


@dataclass
class SignalProposal:
    symbol: str
    direction: str  # BUY / SELL
    execution_type: str  # instant / limit / stop
    entry: float
    stop_loss: float
    take_profit: float
    invalidation: float
    risk_reward: float
    confidence: float
    narrative: str
    analysis_id: int | None = None


class SignalGenerator:
    """Turn an :class:`AnalysisResult` into a :class:`SignalProposal`."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.min_confidence = 0.45
        self.min_rr = 1.5

    def _entry_timeframe(self, result: AnalysisResult) -> str | None:
        for tf in ENTRY_TF_PREFERENCE:
            if tf in result.per_tf:
                return tf
        return next(iter(result.per_tf), None)

    def _current_price(self, result: AnalysisResult, tf: str) -> float:
        return float(result.per_tf[tf]["technical"]["close"])

    def _atr(self, result: AnalysisResult, tf: str) -> float:
        atr = result.per_tf[tf]["technical"].get("atr14")
        if atr is None or atr != atr:  # NaN check
            price = self._current_price(result, tf)
            return price * 0.002  # fallback: 0.2% of price
        return float(atr)

    def generate(self, result: AnalysisResult, persist: bool = True) -> SignalProposal | None:
        """Generate a signal proposal, or ``None`` if no valid setup exists."""
        bias = result.htf_bias
        if bias == "neutral":
            logger.info("No signal for %s: neutral HTF bias", result.symbol)
            return None
        if result.confidence < self.min_confidence:
            logger.info(
                "No signal for %s: confidence %.0f%% below threshold",
                result.symbol,
                result.confidence * 100,
            )
            return None

        tf = self._entry_timeframe(result)
        if tf is None:
            return None

        direction = "BUY" if bias == "bullish" else "SELL"
        price = self._current_price(result, tf)
        atr = self._atr(result, tf)
        smc = result.per_tf[tf]["smc"]

        entry, exec_type, zone_reason = self._select_entry(direction, price, smc, atr)
        stop_loss, invalidation, sl_reason = self._select_stop(
            direction, entry, smc, atr
        )
        take_profit, tp_reason = self._select_target(direction, entry, smc, stop_loss)

        risk = abs(entry - stop_loss)
        reward = abs(take_profit - entry)
        if risk <= 0:
            logger.warning("Invalid risk for %s; skipping signal", result.symbol)
            return None
        rr = round(reward / risk, 2)
        if rr < self.min_rr:
            logger.info(
                "No signal for %s: R:R %.2f below minimum %.2f",
                result.symbol,
                rr,
                self.min_rr,
            )
            return None

        narrative = self._build_narrative(
            result, tf, direction, entry, stop_loss, take_profit,
            invalidation, rr, exec_type, zone_reason, sl_reason, tp_reason,
        )

        proposal = SignalProposal(
            symbol=result.symbol,
            direction=direction,
            execution_type=exec_type,
            entry=round(entry, 6),
            stop_loss=round(stop_loss, 6),
            take_profit=round(take_profit, 6),
            invalidation=round(invalidation, 6),
            risk_reward=rr,
            confidence=result.confidence,
            narrative=narrative,
            analysis_id=result.report_id,
        )

        if persist:
            with session_scope() as session:
                sig = save_signal(
                    session,
                    symbol=proposal.symbol,
                    analysis_id=proposal.analysis_id,
                    direction=proposal.direction,
                    execution_type=proposal.execution_type,
                    entry=proposal.entry,
                    stop_loss=proposal.stop_loss,
                    take_profit=proposal.take_profit,
                    invalidation=proposal.invalidation,
                    risk_reward=proposal.risk_reward,
                    confidence=proposal.confidence,
                    narrative=proposal.narrative,
                    status="pending",
                )
                proposal_id = sig.id
            logger.info(
                "Generated %s %s signal (#%s) entry=%.5f SL=%.5f TP=%.5f RR=%.2f",
                proposal.symbol,
                proposal.direction,
                proposal_id,
                proposal.entry,
                proposal.stop_loss,
                proposal.take_profit,
                proposal.risk_reward,
            )
        return proposal

    # ------------------------------------------------------------------ #
    # Entry / stop / target selection
    # ------------------------------------------------------------------ #
    def _select_entry(
        self, direction: str, price: float, smc: dict[str, Any], atr: float
    ) -> tuple[float, str, str]:
        """Choose an entry price and execution type from SMC zones."""
        obs = smc.get("order_blocks") or []
        fvgs = smc.get("fair_value_gaps") or []

        if direction == "BUY":
            zones = [o for o in obs if o["direction"] == "bullish" and o["top"] <= price]
            zones += [g for g in fvgs if g["direction"] == "bullish" and g["top"] <= price]
            if zones:
                zone = max(zones, key=lambda z: z["top"])  # nearest below price
                entry = (zone["top"] + zone["bottom"]) / 2
                return entry, "limit", "retrace into bullish OB/FVG below price"
            # No discounted zone: momentum/breakout entry above price.
            return price + atr * 0.1, "stop", "breakout continuation entry"
        else:
            zones = [o for o in obs if o["direction"] == "bearish" and o["bottom"] >= price]
            zones += [g for g in fvgs if g["direction"] == "bearish" and g["bottom"] >= price]
            if zones:
                zone = min(zones, key=lambda z: z["bottom"])  # nearest above price
                entry = (zone["top"] + zone["bottom"]) / 2
                return entry, "limit", "retrace into bearish OB/FVG above price"
            return price - atr * 0.1, "stop", "breakdown continuation entry"

    def _select_stop(
        self, direction: str, entry: float, smc: dict[str, Any], atr: float
    ) -> tuple[float, float, str]:
        """Stop placement beyond structure; invalidation = the structural level."""
        pd_zone = smc.get("premium_discount") or {}
        buffer = atr * 0.5
        if direction == "BUY":
            struct = pd_zone.get("range_low", entry - atr * 2)
            stop = min(struct, entry - atr) - buffer
            return stop, struct, "below dealing-range low / swing low"
        else:
            struct = pd_zone.get("range_high", entry + atr * 2)
            stop = max(struct, entry + atr) + buffer
            return stop, struct, "above dealing-range high / swing high"

    def _select_target(
        self, direction: str, entry: float, smc: dict[str, Any], stop: float
    ) -> tuple[float, str]:
        """Target opposing liquidity, else a 3R projection."""
        liq = smc.get("liquidity") or []
        risk = abs(entry - stop)
        default = entry + 3 * risk if direction == "BUY" else entry - 3 * risk

        if direction == "BUY":
            highs = [
                le["price"]
                for le in liq
                if le["kind"] == "equal_highs" and le["price"] > entry
            ]
            if highs:
                return min(highs), "opposing buy-side liquidity (equal highs)"
        else:
            lows = [
                le["price"]
                for le in liq
                if le["kind"] == "equal_lows" and le["price"] < entry
            ]
            if lows:
                return max(lows), "opposing sell-side liquidity (equal lows)"
        return default, "3R projection (no clean liquidity target)"

    def _build_narrative(
        self,
        result: AnalysisResult,
        tf: str,
        direction: str,
        entry: float,
        stop: float,
        tp: float,
        invalidation: float,
        rr: float,
        exec_type: str,
        zone_reason: str,
        sl_reason: str,
        tp_reason: str,
    ) -> str:
        mtf = result.mtf
        return (
            f"{direction} {result.symbol} — {exec_type.upper()} order.\n"
            f"Bias: Higher-timeframe structure is {mtf['htf_bias']} "
            f"(confidence {result.confidence:.0%}, {mtf['aligned_timeframes']}/"
            f"{mtf['counted_timeframes']} timeframes aligned). HTF direction "
            f"{mtf['htf_direction']}, refined on {tf}.\n"
            f"Why: Entry from {zone_reason}; this aligns lower-timeframe timing with "
            f"the dominant bias and seeks {tp_reason}.\n"
            f"Entry: {entry:.5f} ({exec_type}).\n"
            f"Stop: {stop:.5f} — {sl_reason}.\n"
            f"Target: {tp:.5f} — {tp_reason}.\n"
            f"Risk:Reward = {rr:.2f}.\n"
            f"Invalidation: setup is void if price closes beyond {invalidation:.5f}, "
            f"which would break the structure underpinning this idea."
        )


def generate_for_results(
    results: list[AnalysisResult], settings: Settings | None = None
) -> list[SignalProposal]:
    """Generate signals for a batch of analysis results."""
    gen = SignalGenerator(settings)
    out: list[SignalProposal] = []
    for r in results:
        proposal = gen.generate(r)
        if proposal:
            out.append(proposal)
    return out
