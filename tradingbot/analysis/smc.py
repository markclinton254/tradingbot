"""Smart Money Concept (SMC) primitives.

Implements market structure (BOS/CHoCH), order blocks, fair value gaps,
liquidity pools and premium/discount zoning on a cleaned OHLC DataFrame.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import pandas as pd

from tradingbot.analysis.technical import SwingPoint, swing_points


@dataclass
class StructureEvent:
    kind: str  # "BOS" or "CHoCH"
    direction: str  # "bullish" / "bearish"
    time: pd.Timestamp
    price: float


@dataclass
class OrderBlock:
    direction: str  # "bullish" / "bearish"
    top: float
    bottom: float
    time: pd.Timestamp
    mitigated: bool = False


@dataclass
class FairValueGap:
    direction: str  # "bullish" / "bearish"
    top: float
    bottom: float
    time: pd.Timestamp
    filled: bool = False


@dataclass
class LiquidityLevel:
    kind: str  # "equal_highs" / "equal_lows"
    price: float
    touches: int


@dataclass
class MarketStructure:
    trend: str  # bullish / bearish / ranging
    last_event: StructureEvent | None
    events: list[StructureEvent] = field(default_factory=list)
    swing_high: float | None = None
    swing_low: float | None = None


def market_structure(df: pd.DataFrame, left: int = 2, right: int = 2) -> MarketStructure:
    """Derive market structure and BOS/CHoCH events from swing points."""
    swings = swing_points(df, left, right)
    highs = [s for s in swings if s.kind == "high"]
    lows = [s for s in swings if s.kind == "low"]
    if len(highs) < 2 or len(lows) < 2:
        return MarketStructure(trend="ranging", last_event=None)

    events: list[StructureEvent] = []
    trend = "ranging"
    # Walk swing highs/lows in time order, tracking the most recent confirmed
    # high and low to detect breaks of structure and changes of character.
    ordered = sorted(swings, key=lambda s: s.index)
    last_high: SwingPoint | None = None
    last_low: SwingPoint | None = None
    prev_high: SwingPoint | None = None
    prev_low: SwingPoint | None = None

    for sp in ordered:
        if sp.kind == "high":
            prev_high, last_high = last_high, sp
            if prev_high is not None and sp.price > prev_high.price:
                kind = "CHoCH" if trend == "bearish" else "BOS"
                events.append(StructureEvent(kind, "bullish", sp.time, prev_high.price))
                trend = "bullish"
        else:
            prev_low, last_low = last_low, sp
            if prev_low is not None and sp.price < prev_low.price:
                kind = "CHoCH" if trend == "bullish" else "BOS"
                events.append(StructureEvent(kind, "bearish", sp.time, prev_low.price))
                trend = "bearish"

    return MarketStructure(
        trend=trend,
        last_event=events[-1] if events else None,
        events=events[-10:],
        swing_high=highs[-1].price if highs else None,
        swing_low=lows[-1].price if lows else None,
    )


def order_blocks(
    df: pd.DataFrame, lookback: int = 200, min_move_atr: float = 1.0
) -> list[OrderBlock]:
    """Identify recent order blocks.

    A bullish OB is the last down candle before an up-move that breaks the prior
    candle's high; bearish OB is the mirror. ``min_move_atr`` filters weak moves.
    """
    if len(df) < 5:
        return []
    sub = df.tail(lookback).reset_index(drop=True)
    rng = (sub["high"] - sub["low"]).rolling(14, min_periods=1).mean()
    blocks: list[OrderBlock] = []
    for i in range(1, len(sub) - 2):
        body_move = sub["close"].iloc[i + 1] - sub["open"].iloc[i + 1]
        threshold = float(rng.iloc[i]) * min_move_atr
        is_down = sub["close"].iloc[i] < sub["open"].iloc[i]
        is_up = sub["close"].iloc[i] > sub["open"].iloc[i]
        # Bullish OB: down candle followed by strong up displacement.
        if is_down and body_move > threshold and sub["close"].iloc[i + 1] > sub["high"].iloc[i]:
            blocks.append(
                OrderBlock(
                    "bullish",
                    float(sub["high"].iloc[i]),
                    float(sub["low"].iloc[i]),
                    pd.Timestamp(sub["time"].iloc[i]),
                )
            )
        # Bearish OB: up candle followed by strong down displacement.
        elif is_up and -body_move > threshold and sub["close"].iloc[i + 1] < sub["low"].iloc[i]:
            blocks.append(
                OrderBlock(
                    "bearish",
                    float(sub["high"].iloc[i]),
                    float(sub["low"].iloc[i]),
                    pd.Timestamp(sub["time"].iloc[i]),
                )
            )

    # Mark mitigation: has price returned into the block since it formed?
    last_price = float(df["close"].iloc[-1])
    for ob in blocks:
        if ob.direction == "bullish" and last_price <= ob.top:
            ob.mitigated = True
        if ob.direction == "bearish" and last_price >= ob.bottom:
            ob.mitigated = True
    return blocks[-10:]


def fair_value_gaps(df: pd.DataFrame, lookback: int = 200) -> list[FairValueGap]:
    """Detect 3-candle fair value gaps (imbalances)."""
    if len(df) < 3:
        return []
    sub = df.tail(lookback).reset_index(drop=True)
    gaps: list[FairValueGap] = []
    for i in range(2, len(sub)):
        high0 = sub["high"].iloc[i - 2]
        low0 = sub["low"].iloc[i - 2]
        high2 = sub["high"].iloc[i]
        low2 = sub["low"].iloc[i]
        # Bullish FVG: gap between candle i-2 high and candle i low.
        if low2 > high0:
            gaps.append(
                FairValueGap(
                    "bullish", float(low2), float(high0),
                    pd.Timestamp(sub["time"].iloc[i]),
                )
            )
        # Bearish FVG: gap between candle i-2 low and candle i high.
        elif high2 < low0:
            gaps.append(
                FairValueGap(
                    "bearish", float(low0), float(high2),
                    pd.Timestamp(sub["time"].iloc[i]),
                )
            )

    last_price = float(df["close"].iloc[-1])
    for g in gaps:
        if g.bottom <= last_price <= g.top:
            g.filled = True
    return gaps[-10:]


def liquidity_levels(
    df: pd.DataFrame, tolerance: float = 0.0005, left: int = 2, right: int = 2
) -> list[LiquidityLevel]:
    """Find equal highs/lows (liquidity pools) among swing points."""
    swings = swing_points(df, left, right)
    highs = sorted([s.price for s in swings if s.kind == "high"])
    lows = sorted([s.price for s in swings if s.kind == "low"])
    levels: list[LiquidityLevel] = []

    def _cluster(prices: list[float], kind: str) -> None:
        if not prices:
            return
        cluster = [prices[0]]
        for p in prices[1:]:
            if abs(p - cluster[-1]) / max(cluster[-1], 1e-9) <= tolerance:
                cluster.append(p)
            else:
                if len(cluster) >= 2:
                    levels.append(LiquidityLevel(kind, sum(cluster) / len(cluster), len(cluster)))
                cluster = [p]
        if len(cluster) >= 2:
            levels.append(LiquidityLevel(kind, sum(cluster) / len(cluster), len(cluster)))

    _cluster(highs, "equal_highs")
    _cluster(lows, "equal_lows")
    return levels


def premium_discount(df: pd.DataFrame, lookback: int = 100) -> dict[str, Any]:
    """Compute the premium/discount zoning of the recent dealing range."""
    sub = df.tail(lookback)
    if sub.empty:
        return {}
    rng_high = float(sub["high"].max())
    rng_low = float(sub["low"].min())
    equilibrium = (rng_high + rng_low) / 2
    last = float(df["close"].iloc[-1])
    zone = "premium" if last > equilibrium else "discount"
    return {
        "range_high": rng_high,
        "range_low": rng_low,
        "equilibrium": equilibrium,
        "current_price": last,
        "zone": zone,
    }


def analyze_smc(df: pd.DataFrame) -> dict[str, Any]:
    """Run the full SMC analysis and return a serialisable dict."""
    structure = market_structure(df)
    obs = order_blocks(df)
    fvgs = fair_value_gaps(df)
    liq = liquidity_levels(df)
    pd_zone = premium_discount(df)
    return {
        "trend": structure.trend,
        "last_event": asdict(structure.last_event) if structure.last_event else None,
        "events": [asdict(e) for e in structure.events],
        "order_blocks": [asdict(o) for o in obs],
        "fair_value_gaps": [asdict(g) for g in fvgs],
        "liquidity": [asdict(le) for le in liq],
        "premium_discount": pd_zone,
    }
