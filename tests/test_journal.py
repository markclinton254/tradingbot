"""Tests for trade evaluation and journaling."""

from __future__ import annotations

from tradingbot.db.database import session_scope
from tradingbot.db.repository import save_signal, save_trade
from tradingbot.journal.journaler import Journaler, evaluate_trade


def test_evaluate_win():
    review = evaluate_trade(
        "BUY", entry=100, exit_price=115, stop=95, take_profit=115,
        profit=150, planned_rr=3.0,
    )
    assert review.outcome == "win"
    assert review.r_multiple == 3.0


def test_evaluate_loss():
    review = evaluate_trade(
        "BUY", entry=100, exit_price=95, stop=95, take_profit=115,
        profit=-50, planned_rr=3.0,
    )
    assert review.outcome == "loss"
    assert review.r_multiple == -1.0
    assert "stop" in review.improvements.lower()


def test_evaluate_sell_win():
    review = evaluate_trade("SELL", entry=100, exit_price=90, stop=105, take_profit=85, profit=100)
    assert review.outcome == "win"
    assert review.r_multiple == 2.0


def test_journal_closed_trades(db):
    with session_scope() as s:
        sig = save_signal(
            s, symbol="XAUUSD", direction="BUY", execution_type="limit",
            entry=100, stop_loss=95, take_profit=115, invalidation=94,
            risk_reward=3.0, confidence=0.8, narrative="x", status="pending",
        )
        save_trade(
            s, signal_id=sig.id, symbol="XAUUSD", direction="BUY", volume=1.0,
            entry_price=100, stop_loss=95, take_profit=115, exit_price=115,
            profit=150, status="closed",
        )
    created = Journaler().journal_closed_trades()
    assert created == 1
    # Running again should not duplicate.
    assert Journaler().journal_closed_trades() == 0
