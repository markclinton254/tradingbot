"""ICT (Inner Circle Trader) concepts.

Covers trading sessions / killzones, liquidity sweeps, displacement legs and the
Optimal Trade Entry (OTE) retracement zone.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd

from tradingbot.analysis.technical import atr, swing_points

# Killzones in broker/server time (approx UTC). (start_hour, end_hour)
KILLZONES = {
    "asian": (0, 6),
    "london": (7, 10),
    "ny_am": (12, 15),
    "ny_pm": (17, 20),
}


@dataclass
class LiquiditySweep:
    direction: str  # "bullish" (swept lows) / "bearish" (swept highs)
    level: float
    time: pd.Timestamp


@dataclass
class Displacement:
    direction: str
    magnitude_atr: float
    time: pd.Timestamp


def active_killzone(ts: pd.Timestamp) -> str | None:
    """Return the active killzone name for a timestamp, if any."""
    hour = ts.hour
    for name, (start, end) in KILLZONES.items():
        if start <= hour < end:
            return name
    return None


def detect_liquidity_sweeps(
    df: pd.DataFrame, left: int = 2, right: int = 2
) -> list[LiquiditySweep]:
    """Detect sweeps where price wicks beyond a swing level then closes back."""
    swings = swing_points(df, left, right)
    sweeps: list[LiquiditySweep] = []
    if df.empty:
        return sweeps
    last = df.iloc[-1]
    recent = df.tail(10)
    for sp in swings[-20:]:
        if sp.kind == "high":
            # Bearish sweep: price spiked above swing high but closed below it.
            if (recent["high"] > sp.price).any() and last["close"] < sp.price:
                sweeps.append(LiquiditySweep("bearish", sp.price, pd.Timestamp(last["time"])))
        else:
            if (recent["low"] < sp.price).any() and last["close"] > sp.price:
                sweeps.append(LiquiditySweep("bullish", sp.price, pd.Timestamp(last["time"])))
    # De-duplicate by level.
    seen: set[float] = set()
    unique: list[LiquiditySweep] = []
    for s in sweeps:
        if s.level not in seen:
            unique.append(s)
            seen.add(s.level)
    return unique[-5:]


def detect_displacement(df: pd.DataFrame, threshold_atr: float = 1.5) -> Displacement | None:
    """Detect a recent displacement (momentum) candle relative to ATR."""
    if len(df) < 16:
        return None
    a = atr(df).iloc[-1]
    if pd.isna(a) or a == 0:
        return None
    last = df.iloc[-1]
    body = last["close"] - last["open"]
    magnitude = abs(body) / a
    if magnitude >= threshold_atr:
        direction = "bullish" if body > 0 else "bearish"
        return Displacement(direction, float(magnitude), pd.Timestamp(last["time"]))
    return None


def optimal_trade_entry(
    df: pd.DataFrame, direction: str, lookback: int = 50
) -> dict[str, float] | None:
    """Compute the OTE retracement zone (0.62–0.79) for the latest leg.

    For a bullish bias the leg is measured from the recent swing low to swing
    high; the OTE zone is the 62–79% retracement of that leg.
    """
    sub = df.tail(lookback)
    if sub.empty:
        return None
    high = float(sub["high"].max())
    low = float(sub["low"].min())
    if high <= low:
        return None
    leg = high - low
    if direction == "bullish":
        return {
            "level_62": high - leg * 0.62,
            "level_705": high - leg * 0.705,
            "level_79": high - leg * 0.79,
            "swing_high": high,
            "swing_low": low,
        }
    return {
        "level_62": low + leg * 0.62,
        "level_705": low + leg * 0.705,
        "level_79": low + leg * 0.79,
        "swing_high": high,
        "swing_low": low,
    }


def analyze_ict(df: pd.DataFrame, bias: str = "neutral") -> dict[str, Any]:
    """Run the full ICT analysis and return a serialisable dict."""
    last_time = pd.Timestamp(df["time"].iloc[-1]) if not df.empty else pd.Timestamp.utcnow()
    sweeps = detect_liquidity_sweeps(df)
    disp = detect_displacement(df)
    ote_dir = bias if bias in ("bullish", "bearish") else "bullish"
    ote = optimal_trade_entry(df, ote_dir)
    return {
        "killzone": active_killzone(last_time),
        "liquidity_sweeps": [asdict(s) for s in sweeps],
        "displacement": asdict(disp) if disp else None,
        "ote": ote,
        "ote_direction": ote_dir,
    }
