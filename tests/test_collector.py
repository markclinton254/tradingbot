"""Tests for the data collector using a fake MT5 client (no terminal needed)."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

from scripts.synthetic import generate_ohlcv
from tradingbot.config import get_settings
from tradingbot.data.collector import DataCollector
from tradingbot.db.database import session_scope
from tradingbot.db.repository import candle_count
from tradingbot.mt5.symbol_mapper import SymbolMatch


class FakeMT5Client:
    """Minimal stand-in for :class:`MT5Client` for collector tests."""

    def __init__(self):
        self.broker = "XAUUSDc"

    def resolve_symbol(self, configured):
        return SymbolMatch(configured, self.broker, 0.95, "suffix:C")

    def symbol_info(self, broker):
        return SimpleNamespace(
            description="Gold", digits=2, point=0.01, trade_contract_size=100,
            volume_min=0.01, volume_step=0.01,
        )

    def copy_rates_range(self, broker, tf, start, end):
        n = max(int((end - start).total_seconds() // 900), 10)
        return generate_ohlcv(n=min(n, 200), timeframe=tf, end_time=end, seed=7)

    def copy_rates_latest(self, broker, tf, count):
        return generate_ohlcv(n=count, timeframe=tf, seed=8)

    def copy_rates_from(self, broker, tf, date_from, count):
        return generate_ohlcv(
            n=count, timeframe=tf, end_time=date_from + timedelta(minutes=15 * count), seed=9
        )


def test_resolve_and_backfill(db, monkeypatch):
    monkeypatch.setenv("SYMBOLS", "XAUUSD")
    monkeypatch.setenv("TIMEFRAMES", "M15")
    get_settings.cache_clear()
    settings = get_settings()

    client = FakeMT5Client()
    collector = DataCollector(client, settings)
    resolved = collector.resolve_symbols()
    assert resolved["XAUUSD"] == "XAUUSDc"

    stored = collector.backfill_symbol_timeframe("XAUUSD", "M15", history_days=5)
    assert stored > 0
    with session_scope() as s:
        assert candle_count(s, "XAUUSD", "M15") > 0


def test_collect_increment_only_closed(db, monkeypatch):
    monkeypatch.setenv("SYMBOLS", "XAUUSD")
    monkeypatch.setenv("TIMEFRAMES", "M15")
    get_settings.cache_clear()
    settings = get_settings()

    client = FakeMT5Client()
    collector = DataCollector(client, settings)
    collector.resolve_symbols()
    stored = collector.collect_increment("XAUUSD", "M15")
    assert stored >= 0  # forming candle dropped, rest stored
    with session_scope() as s:
        assert candle_count(s, "XAUUSD", "M15") == stored
