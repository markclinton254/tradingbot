"""Generate synthetic OHLCV data for local testing without MT5.

Produces deterministic, structurally-realistic candles (trending + ranging
segments) so the analysis/signal/journal pipeline can be exercised on any
platform.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from tradingbot.mt5.client import TF_MINUTES
from tradingbot.utils import utcnow


def generate_ohlcv(
    n: int = 500,
    timeframe: str = "M15",
    start_price: float = 2000.0,
    trend: float = 0.5,
    volatility: float = 1.5,
    seed: int = 42,
    end_time: datetime | None = None,
) -> pd.DataFrame:
    """Generate ``n`` synthetic candles ending at ``end_time``.

    Args:
        trend: per-bar drift (positive = uptrend, negative = downtrend).
        volatility: per-bar standard deviation of returns.
    """
    rng = np.random.default_rng(seed)
    minutes = TF_MINUTES[timeframe]
    end_time = end_time or utcnow().replace(second=0, microsecond=0)
    times = [end_time - timedelta(minutes=minutes * (n - i)) for i in range(n)]

    # Random walk with drift; alternate trend direction in blocks for structure.
    returns = rng.normal(loc=0.0, scale=volatility, size=n)
    drift = np.full(n, trend)
    block = max(n // 5, 1)
    for b in range(0, n, block):
        drift[b : b + block] *= (-1) ** (b // block)
    closes = start_price + np.cumsum(returns + drift)
    closes = np.maximum(closes, 1.0)

    opens = np.empty(n)
    opens[0] = start_price
    opens[1:] = closes[:-1]
    highs = np.maximum(opens, closes) + np.abs(rng.normal(0, volatility, n))
    lows = np.minimum(opens, closes) - np.abs(rng.normal(0, volatility, n))
    vol = rng.integers(100, 1000, n)

    return pd.DataFrame(
        {
            "time": times,
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "tick_volume": vol,
            "spread": rng.integers(1, 30, n),
            "real_volume": vol * 10,
        }
    )


def generate_multi_timeframe(
    timeframes: list[str], n: int = 400, **kwargs
) -> dict[str, pd.DataFrame]:
    """Generate aligned synthetic data for several timeframes."""
    return {tf: generate_ohlcv(n=n, timeframe=tf, **kwargs) for tf in timeframes}
