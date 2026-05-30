"""Analysis engine: orchestrates per-timeframe + multi-timeframe analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from tradingbot.analysis import ict as ict_mod
from tradingbot.analysis import smc as smc_mod
from tradingbot.analysis import technical as tech_mod
from tradingbot.analysis.multi_timeframe import combine
from tradingbot.analysis.narrative import build_narrative
from tradingbot.config import Settings, get_settings
from tradingbot.db.database import session_scope
from tradingbot.db.repository import get_candles, save_analysis
from tradingbot.logging_config import get_logger

logger = get_logger(__name__)

# Minimum candles required per timeframe to produce meaningful analysis.
MIN_CANDLES = 30


@dataclass
class AnalysisResult:
    symbol: str
    htf_bias: str
    confidence: float
    mtf: dict[str, Any]
    per_tf: dict[str, dict[str, Any]]
    narrative: str
    report_id: int | None = None
    indicators: dict[str, dict[str, float]] = field(default_factory=dict)


class AnalysisEngine:
    """Run SMC + ICT + technical analysis across all configured timeframes."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def analyze_timeframe(self, df: pd.DataFrame, bias: str = "neutral") -> dict[str, Any]:
        """Run all analysis modules on a single timeframe DataFrame."""
        technical = tech_mod.compute_indicators(df)
        technical["trend"] = tech_mod.trend_from_emas(df)
        smc = smc_mod.analyze_smc(df)
        ict = ict_mod.analyze_ict(df, bias=smc.get("trend", bias))
        return {"technical": technical, "smc": smc, "ict": ict}

    def analyze_symbol(
        self, symbol: str, data: dict[str, pd.DataFrame] | None = None, persist: bool = True
    ) -> AnalysisResult:
        """Analyze a single symbol across all timeframes.

        Args:
            symbol: configured symbol name.
            data: optional pre-loaded {timeframe: DataFrame}; loaded from DB if None.
            persist: whether to save the report to the database.
        """
        per_tf: dict[str, dict[str, Any]] = {}
        indicators: dict[str, dict[str, float]] = {}

        for tf in self.settings.timeframes:
            df = data.get(tf) if data else self._load(symbol, tf)
            if df is None or len(df) < MIN_CANDLES:
                logger.debug("Skipping %s %s: insufficient candles", symbol, tf)
                continue
            analysis = self.analyze_timeframe(df)
            per_tf[tf] = analysis
            indicators[tf] = analysis["technical"]

        if not per_tf:
            mtf = {
                "htf_bias": "neutral",
                "score": 0.0,
                "confidence": 0.0,
                "htf_direction": "neutral",
                "ltf_direction": "neutral",
                "aligned_timeframes": 0,
                "counted_timeframes": 0,
            }
            narrative = f"No sufficient data to analyze {symbol}."
        else:
            mtf = combine(per_tf)
            narrative = build_narrative(symbol, per_tf, mtf)

        result = AnalysisResult(
            symbol=symbol,
            htf_bias=mtf["htf_bias"],
            confidence=mtf["confidence"],
            mtf=mtf,
            per_tf=per_tf,
            narrative=narrative,
            indicators=indicators,
        )

        if persist:
            with session_scope() as session:
                report = save_analysis(
                    session,
                    symbol=symbol,
                    htf_bias=mtf["htf_bias"],
                    confidence=mtf["confidence"],
                    narrative=narrative,
                    details={"mtf": mtf, "per_tf": per_tf},
                )
                result.report_id = report.id
            logger.info(
                "Analyzed %s: bias=%s confidence=%.0f%% (report #%s)",
                symbol,
                mtf["htf_bias"],
                mtf["confidence"] * 100,
                result.report_id,
            )
        return result

    def analyze_all(self) -> list[AnalysisResult]:
        """Analyze all configured symbols."""
        return [self.analyze_symbol(s) for s in self.settings.symbols]

    @staticmethod
    def _load(symbol: str, timeframe: str) -> pd.DataFrame:
        with session_scope() as session:
            return get_candles(session, symbol, timeframe)
