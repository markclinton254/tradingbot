"""Tests for the database repository (idempotent upserts, queries)."""

from __future__ import annotations

from scripts.synthetic import generate_ohlcv
from tradingbot.db.database import session_scope
from tradingbot.db.repository import (
    candle_count,
    get_candles,
    latest_candle_time,
    save_analysis,
    save_signal,
    upsert_candles,
    upsert_symbol_map,
)


def test_upsert_candles_idempotent(db):
    df = generate_ohlcv(n=50, seed=10)
    with session_scope() as s:
        upsert_candles(s, "XAUUSD", "M15", df)
    with session_scope() as s:
        assert candle_count(s, "XAUUSD", "M15") == 50
    # Re-insert overlapping data: count must not grow.
    with session_scope() as s:
        upsert_candles(s, "XAUUSD", "M15", df)
    with session_scope() as s:
        assert candle_count(s, "XAUUSD", "M15") == 50


def test_latest_candle_time(db):
    df = generate_ohlcv(n=20, seed=11)
    with session_scope() as s:
        upsert_candles(s, "EURUSD", "H1", df)
    with session_scope() as s:
        last = latest_candle_time(s, "EURUSD", "H1")
    assert last is not None


def test_get_candles_sorted(db):
    df = generate_ohlcv(n=30, seed=12)
    with session_scope() as s:
        upsert_candles(s, "EURUSD", "M5", df)
    with session_scope() as s:
        loaded = get_candles(s, "EURUSD", "M5")
    assert list(loaded["time"]) == sorted(loaded["time"])


def test_symbol_map_upsert(db):
    with session_scope() as s:
        upsert_symbol_map(s, configured_symbol="XAUUSD", broker_symbol="XAUUSDc", confidence=0.95)
    with session_scope() as s:
        upsert_symbol_map(s, configured_symbol="XAUUSD", broker_symbol="XAUUSD.m", confidence=0.9)
    from tradingbot.db.repository import get_symbol_map

    with session_scope() as s:
        m = get_symbol_map(s, "XAUUSD")
        assert m.broker_symbol == "XAUUSD.m"


def test_save_analysis_and_signal(db):
    with session_scope() as s:
        report = save_analysis(s, "XAUUSD", "bullish", 0.8, "narrative text", {"k": "v"})
        rid = report.id
    with session_scope() as s:
        sig = save_signal(
            s,
            symbol="XAUUSD",
            analysis_id=rid,
            direction="BUY",
            execution_type="limit",
            entry=100,
            stop_loss=95,
            take_profit=115,
            invalidation=94,
            risk_reward=3.0,
            confidence=0.8,
            narrative="why",
            status="pending",
        )
        assert sig.id is not None
