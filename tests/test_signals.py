"""Tests for signal generation and position sizing."""

from __future__ import annotations

from tradingbot.analysis.engine import AnalysisResult
from tradingbot.execution.executor import position_size
from tradingbot.signals.generator import SignalGenerator


def test_position_size_basic():
    # $10k balance, 1% risk = $100. distance 10, tick_size 1, tick_value 1
    # loss_per_lot = 10 * 1 = 10 -> 10 lots
    lots = position_size(10000, 1.0, entry=100, stop_loss=90, tick_value=1, tick_size=1)
    assert lots == 10.0


def test_position_size_clamped_min():
    lots = position_size(100, 1.0, entry=100, stop_loss=50, tick_value=10, tick_size=1)
    assert lots == 0.01


def _bullish_result():
    price = 100.0
    smc = {
        "trend": "bullish",
        "order_blocks": [
            {"direction": "bullish", "top": 98.0, "bottom": 97.0, "time": "t", "mitigated": False}
        ],
        "fair_value_gaps": [],
        "liquidity": [{"kind": "equal_highs", "price": 110.0, "touches": 3}],
        "premium_discount": {
            "range_high": 105, "range_low": 95, "equilibrium": 100, "zone": "premium",
        },
    }
    per_tf = {
        "M15": {
            "technical": {"close": price, "atr14": 1.0},
            "smc": smc,
            "ict": {},
        }
    }
    return AnalysisResult(
        symbol="XAUUSD",
        htf_bias="bullish",
        confidence=0.8,
        mtf={
            "htf_bias": "bullish",
            "htf_direction": "bullish",
            "ltf_direction": "bullish",
            "aligned_timeframes": 3,
            "counted_timeframes": 3,
            "score": 0.6,
            "confidence": 0.8,
        },
        per_tf=per_tf,
        narrative="",
        report_id=None,
    )


def test_generate_buy_signal():
    gen = SignalGenerator()
    proposal = gen.generate(_bullish_result(), persist=False)
    assert proposal is not None
    assert proposal.direction == "BUY"
    assert proposal.stop_loss < proposal.entry < proposal.take_profit
    assert proposal.risk_reward >= gen.min_rr
    assert proposal.execution_type in {"limit", "stop", "instant"}
    assert "Invalidation" in proposal.narrative


def test_no_signal_when_neutral():
    res = _bullish_result()
    res.htf_bias = "neutral"
    res.mtf["htf_bias"] = "neutral"
    gen = SignalGenerator()
    assert gen.generate(res, persist=False) is None


def test_no_signal_low_confidence():
    res = _bullish_result()
    res.confidence = 0.1
    gen = SignalGenerator()
    assert gen.generate(res, persist=False) is None
