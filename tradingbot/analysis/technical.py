"""Pure-pandas technical indicators and swing-point detection.

No third-party TA dependency is used so the analysis layer stays lightweight and
deterministic across environments.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(window=period, min_periods=1).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    out = 100 - (100 / (1 + rs))
    # When there are no losses (avg_loss == 0) but gains exist, RSI is 100.
    out = out.mask((avg_loss == 0) & (avg_gain > 0), 100.0)
    # When neither gains nor losses, treat as neutral.
    out = out.mask((avg_loss == 0) & (avg_gain == 0), 50.0)
    return out.fillna(50.0)


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    tr = pd.concat(
        [(high - low), (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def macd(
    series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> pd.DataFrame:
    macd_line = ema(series, fast) - ema(series, slow)
    signal_line = ema(macd_line, signal)
    hist = macd_line - signal_line
    return pd.DataFrame({"macd": macd_line, "signal": signal_line, "hist": hist})


@dataclass
class SwingPoint:
    index: int
    time: pd.Timestamp
    price: float
    kind: str  # "high" or "low"


def swing_points(df: pd.DataFrame, left: int = 2, right: int = 2) -> list[SwingPoint]:
    """Detect fractal swing highs/lows.

    A swing high has ``left`` lower highs before and ``right`` lower highs after
    it (mirror for swing lows).
    """
    highs = df["high"].values
    lows = df["low"].values
    times = pd.to_datetime(df["time"]).values
    points: list[SwingPoint] = []
    n = len(df)
    for i in range(left, n - right):
        window_high = highs[i - left : i + right + 1]
        window_low = lows[i - left : i + right + 1]
        if highs[i] == window_high.max() and (window_high.argmax() == left):
            points.append(SwingPoint(i, pd.Timestamp(times[i]), float(highs[i]), "high"))
        elif lows[i] == window_low.min() and (window_low.argmin() == left):
            points.append(SwingPoint(i, pd.Timestamp(times[i]), float(lows[i]), "low"))
    return points


def trend_from_emas(df: pd.DataFrame, fast: int = 50, slow: int = 200) -> str:
    """Classify trend using fast/slow EMA relationship and slope."""
    if len(df) < 5:
        return "neutral"
    close = df["close"]
    ef = ema(close, min(fast, len(df)))
    es = ema(close, min(slow, len(df)))
    last_fast, last_slow = ef.iloc[-1], es.iloc[-1]
    slope = ef.iloc[-1] - ef.iloc[max(0, len(ef) - 5)]
    if last_fast > last_slow and slope > 0:
        return "bullish"
    if last_fast < last_slow and slope < 0:
        return "bearish"
    return "neutral"


def compute_indicators(df: pd.DataFrame) -> dict[str, float]:
    """Compute a snapshot of indicator values at the latest candle."""
    if df.empty:
        return {}
    close = df["close"]
    macd_df = macd(close)
    return {
        "close": float(close.iloc[-1]),
        "ema20": float(ema(close, 20).iloc[-1]),
        "ema50": float(ema(close, 50).iloc[-1]),
        "ema200": float(ema(close, min(200, len(df))).iloc[-1]),
        "rsi14": float(rsi(close).iloc[-1]),
        "atr14": float(atr(df).iloc[-1]) if len(df) > 14 else float("nan"),
        "macd": float(macd_df["macd"].iloc[-1]),
        "macd_signal": float(macd_df["signal"].iloc[-1]),
        "macd_hist": float(macd_df["hist"].iloc[-1]),
    }
