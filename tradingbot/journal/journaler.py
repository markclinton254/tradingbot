"""Journaling: review closed trades and suggest improvements."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select

from tradingbot.config import Settings, get_settings
from tradingbot.db.database import session_scope
from tradingbot.db.models import JournalEntry, Signal, Trade
from tradingbot.db.repository import save_journal
from tradingbot.logging_config import get_logger

logger = get_logger(__name__)


@dataclass
class TradeReview:
    outcome: str  # win / loss / breakeven
    r_multiple: float | None
    review: str
    improvements: str


def _r_multiple(
    direction: str,
    entry: float | None,
    exit_price: float | None,
    stop: float | None,
) -> float | None:
    """Compute the realised R multiple from price levels."""
    if entry is None or exit_price is None or stop is None:
        return None
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    move = (exit_price - entry) if direction == "BUY" else (entry - exit_price)
    return round(move / risk, 2)


def evaluate_trade(
    direction: str,
    entry: float | None,
    exit_price: float | None,
    stop: float | None,
    take_profit: float | None,
    profit: float | None,
    planned_rr: float | None = None,
) -> TradeReview:
    """Produce a structured review and improvement notes for a closed trade."""
    r = _r_multiple(direction, entry, exit_price, stop)

    if r is not None:
        if r > 0.1:
            outcome = "win"
        elif r < -0.1:
            outcome = "loss"
        else:
            outcome = "breakeven"
    elif profit is not None:
        outcome = "win" if profit > 0 else "loss" if profit < 0 else "breakeven"
    else:
        outcome = "breakeven"

    review_parts = [
        f"{direction} trade closed as a {outcome.upper()}."
    ]
    if entry is not None and exit_price is not None:
        review_parts.append(f"Entry {entry:.5f} -> exit {exit_price:.5f}.")
    if r is not None:
        review_parts.append(f"Realised {r:+.2f}R.")
    if profit is not None:
        review_parts.append(f"P/L {profit:+.2f}.")

    improvements: list[str] = []
    if outcome == "loss":
        if r is not None and r <= -1.0:
            improvements.append(
                "Full stop hit — re-check that entry was taken from a fresh, "
                "unmitigated zone and that a liquidity sweep preceded the entry."
            )
        improvements.append(
            "Confirm the entry was aligned with higher-timeframe bias and not "
            "counter-trend."
        )
    elif outcome == "win":
        if r is not None and planned_rr is not None and r < planned_rr * 0.6:
            improvements.append(
                f"Captured {r:.2f}R vs planned {planned_rr:.2f}R — consider scaling "
                "out later or trailing more loosely to let winners run."
            )
        else:
            improvements.append(
                "Process followed and target reached — repeat this setup quality."
            )
    else:
        improvements.append(
            "Break-even outcome — review whether the stop was moved to break-even "
            "too early before the trade had room to develop."
        )

    if planned_rr is not None and planned_rr < 2.0:
        improvements.append(
            f"Planned R:R was {planned_rr:.2f}; prioritise setups offering >=2R for "
            "positive expectancy."
        )

    return TradeReview(
        outcome=outcome,
        r_multiple=r,
        review=" ".join(review_parts),
        improvements=" ".join(improvements),
    )


class Journaler:
    """Create journal entries for closed trades lacking one."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def journal_closed_trades(self) -> int:
        """Journal all closed trades that do not yet have an entry.

        Returns the number of journal entries created.
        """
        created = 0
        with session_scope() as session:
            journaled_ids = {
                jid
                for (jid,) in session.execute(
                    select(JournalEntry.trade_id).where(JournalEntry.trade_id.isnot(None))
                ).all()
            }
            closed_trades = session.execute(
                select(Trade).where(Trade.status == "closed")
            ).scalars().all()

            for trade in closed_trades:
                if trade.id in journaled_ids:
                    continue
                planned_rr = None
                if trade.signal_id:
                    sig = session.get(Signal, trade.signal_id)
                    planned_rr = sig.risk_reward if sig else None

                review = evaluate_trade(
                    trade.direction,
                    trade.entry_price,
                    trade.exit_price,
                    trade.stop_loss,
                    trade.take_profit,
                    trade.profit,
                    planned_rr,
                )
                save_journal(
                    session,
                    trade_id=trade.id,
                    signal_id=trade.signal_id,
                    symbol=trade.symbol,
                    outcome=review.outcome,
                    r_multiple=review.r_multiple,
                    profit=trade.profit,
                    review=review.review,
                    improvements=review.improvements,
                )
                created += 1
        if created:
            logger.info("Journaled %d closed trade(s)", created)
        return created
