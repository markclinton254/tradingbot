"""Tests for configured->broker symbol mapping."""

from __future__ import annotations

import pytest

from tradingbot.mt5.symbol_mapper import best_match, map_symbols, normalize_symbol


def test_normalize():
    assert normalize_symbol("XAUUSD.m") == "XAUUSDM"
    assert normalize_symbol("eur/usd") == "EURUSD"


@pytest.mark.parametrize(
    "configured,broker_list,expected",
    [
        ("XAUUSD", ["XAUUSD", "EURUSD"], "XAUUSD"),
        ("XAUUSD", ["XAUUSDc", "EURUSDc"], "XAUUSDc"),
        ("XAUUSD", ["XAUUSD.m", "EURUSD.m"], "XAUUSD.m"),
        ("XAUUSD", ["XAUUSDmicro", "EURUSD"], "XAUUSDmicro"),
        ("XAUUSD", ["m.XAUUSD", "m.EURUSD"], "m.XAUUSD"),
        ("EURUSD", ["XAUUSDc", "EURUSDc", "GBPUSDc"], "EURUSDc"),
    ],
)
def test_best_match(configured, broker_list, expected):
    match = best_match(configured, broker_list)
    assert match is not None
    assert match.broker == expected


def test_prefers_exact_over_suffix():
    match = best_match("XAUUSD", ["XAUUSDc", "XAUUSD", "XAUUSD.raw"])
    assert match.broker == "XAUUSD"
    assert match.confidence == 1.0


def test_prefers_shortest_suffix():
    match = best_match("XAUUSD", ["XAUUSDmicro", "XAUUSDc"])
    assert match.broker == "XAUUSDc"


def test_no_match_returns_none():
    assert best_match("XAUUSD", ["EURUSD", "GBPJPY"]) is None


def test_map_symbols_batch():
    result = map_symbols(["XAUUSD", "EURUSD"], ["XAUUSDc", "EURUSDc"])
    assert result["XAUUSD"].broker == "XAUUSDc"
    assert result["EURUSD"].broker == "EURUSDc"
