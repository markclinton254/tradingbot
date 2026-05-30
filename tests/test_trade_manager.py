"""Tests for break-even and trailing-stop logic."""

from __future__ import annotations

from tradingbot.trade_manager.manager import breakeven_stop, trailing_stop


def test_breakeven_triggers_for_buy():
    # entry 100, stop 90 (risk 10). At 110 (1R) -> move to BE.
    assert breakeven_stop("BUY", 100, 110, 90) == 100
    assert breakeven_stop("BUY", 100, 105, 90) is None


def test_breakeven_triggers_for_sell():
    assert breakeven_stop("SELL", 100, 90, 110) == 100
    assert breakeven_stop("SELL", 100, 95, 110) is None


def test_trailing_only_moves_favourably_buy():
    # price 120, current stop 100, trail 10 -> 110 (improvement)
    assert trailing_stop("BUY", 120, 100, 10) == 110
    # price drops, no improvement
    assert trailing_stop("BUY", 105, 110, 10) is None


def test_trailing_only_moves_favourably_sell():
    assert trailing_stop("SELL", 80, 100, 10) == 90
    assert trailing_stop("SELL", 95, 90, 10) is None
