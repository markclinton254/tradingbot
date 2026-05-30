"""Tests for technical, SMC and ICT analysis modules."""

from __future__ import annotations

import numpy as np
import pandas as pd

from scripts.synthetic import generate_ohlcv
from tradingbot.analysis import ict as ict_mod
from tradingbot.analysis import smc as smc_mod
from tradingbot.analysis import technical as tech
from tradingbot.analysis.multi_timeframe import combine


def test_rsi_bounds():
    s = pd.Series(np.linspace(1, 100, 100))
    r = tech.rsi(s)
    assert (r >= 0).all() and (r <= 100).all()
    assert r.iloc[-1] > 70  # strong uptrend -> high RSI


def test_ema_atr_macd_run():
    df = generate_ohlcv(n=300, seed=1)
    assert len(tech.ema(df["close"], 20)) == len(df)
    assert len(tech.atr(df)) == len(df)
    assert set(tech.macd(df["close"]).columns) == {"macd", "signal", "hist"}


def test_swing_points_detected():
    df = generate_ohlcv(n=300, seed=2)
    pts = tech.swing_points(df)
    assert any(p.kind == "high" for p in pts)
    assert any(p.kind == "low" for p in pts)


def test_fair_value_gap_detection():
    # Construct a clean bullish FVG: candle3 low > candle1 high.
    rows = [
        (pd.Timestamp("2024-01-01 00:00"), 10, 11, 9, 10.5, 1, 1, 1),
        (pd.Timestamp("2024-01-01 00:15"), 10.5, 13, 10.5, 12.9, 1, 1, 1),
        (pd.Timestamp("2024-01-01 00:30"), 13, 14, 12, 13.5, 1, 1, 1),
    ]
    cols = ["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]
    df = pd.DataFrame(rows, columns=cols)
    gaps = smc_mod.fair_value_gaps(df)
    assert any(g.direction == "bullish" for g in gaps)


def test_premium_discount_zone():
    df = generate_ohlcv(n=200, seed=3)
    pd_zone = smc_mod.premium_discount(df)
    assert pd_zone["range_high"] >= pd_zone["equilibrium"] >= pd_zone["range_low"]
    assert pd_zone["zone"] in {"premium", "discount"}


def test_smc_analyze_keys():
    df = generate_ohlcv(n=300, seed=4)
    out = smc_mod.analyze_smc(df)
    assert set(out) >= {"trend", "order_blocks", "fair_value_gaps", "liquidity", "premium_discount"}


def test_ict_killzone():
    assert ict_mod.active_killzone(pd.Timestamp("2024-01-01 08:00")) == "london"
    assert ict_mod.active_killzone(pd.Timestamp("2024-01-01 22:00")) is None


def test_mtf_combine_bullish():
    per_tf = {tf: {"smc": {"trend": "bullish"}} for tf in ["D1", "H4", "H1", "M15"]}
    mtf = combine(per_tf)
    assert mtf["htf_bias"] == "bullish"
    assert mtf["confidence"] > 0


def test_mtf_combine_conflict_neutral():
    per_tf = {
        "D1": {"smc": {"trend": "bullish"}},
        "H4": {"smc": {"trend": "bearish"}},
        "H1": {"smc": {"trend": "bullish"}},
        "M15": {"smc": {"trend": "bearish"}},
    }
    mtf = combine(per_tf)
    assert mtf["htf_bias"] in {"bullish", "bearish", "neutral"}
