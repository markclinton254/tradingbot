"""Tests for OHLCV cleaning and gap detection."""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from tradingbot.data.cleaner import clean_candles, detect_gaps

_COLS = ["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]


def _df(rows):
    return pd.DataFrame(rows, columns=_COLS)


def test_clean_dedup_and_sort():
    t0 = datetime(2024, 1, 1)
    df = _df(
        [
            (t0 + timedelta(minutes=15), 2, 3, 1, 2.5, 10, 5, 100),
            (t0, 1, 2, 0.5, 1.5, 10, 5, 100),
            (t0, 1, 2, 0.5, 1.6, 12, 5, 100),  # duplicate time, kept last
        ]
    )
    out = clean_candles(df, "M15")
    assert len(out) == 2
    assert list(out["time"]) == [t0, t0 + timedelta(minutes=15)]
    assert out.iloc[0]["close"] == 1.6  # last duplicate wins


def test_clean_repairs_ohlc_bounds():
    t0 = datetime(2024, 1, 1)
    # high below open/close, low above -> should be repaired
    df = _df([(t0, 5, 4, 6, 5.5, 10, 5, 100)])
    out = clean_candles(df, "M15")
    row = out.iloc[0]
    assert row["high"] >= max(row["open"], row["close"])
    assert row["low"] <= min(row["open"], row["close"])


def test_clean_drops_nonpositive_prices():
    t0 = datetime(2024, 1, 1)
    df = _df(
        [
            (t0, 0, 0, 0, 0, 10, 5, 100),
            (t0 + timedelta(minutes=15), 1, 2, 0.5, 1.5, 10, 5, 100),
        ]
    )
    out = clean_candles(df, "M15")
    assert len(out) == 1


def test_detect_gaps():
    t0 = datetime(2024, 1, 1)
    df = _df(
        [
            (t0, 1, 2, 0.5, 1.5, 10, 5, 100),
            (t0 + timedelta(minutes=15), 1, 2, 0.5, 1.5, 10, 5, 100),
            (t0 + timedelta(minutes=120), 1, 2, 0.5, 1.5, 10, 5, 100),  # gap
        ]
    )
    gaps = detect_gaps(df, "M15")
    assert len(gaps) == 1


def test_clean_empty():
    assert clean_candles(pd.DataFrame()).empty
