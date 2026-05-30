"""Trade manager: monitors open positions and adjusts stops/targets."""

from __future__ import annotations

from typing import Any

from tradingbot.config import Settings, get_settings
from tradingbot.db.database import session_scope
from tradingbot.db.repository import get_trade_by_ticket, open_trades
from tradingbot.logging_config import get_logger
from tradingbot.mt5.client import MT5Client
from tradingbot.utils import utcnow

logger = get_logger(__name__)


def breakeven_stop(
    direction: str,
    entry: float,
    current_price: float,
    initial_stop: float,
    trigger_r: float = 1.0,
    offset: float = 0.0,
) -> float | None:
    """Return a new break-even stop once price reaches ``trigger_r`` of risk.

    Returns ``None`` if the trigger has not been reached yet.
    """
    risk = abs(entry - initial_stop)
    if risk <= 0:
        return None
    if direction == "BUY":
        if current_price - entry >= trigger_r * risk:
            return entry + offset
    else:
        if entry - current_price >= trigger_r * risk:
            return entry - offset
    return None


def trailing_stop(
    direction: str,
    current_price: float,
    current_stop: float,
    trail_distance: float,
) -> float | None:
    """Return a tightened trailing stop, or ``None`` if no improvement.

    The stop only ever moves in the favourable direction.
    """
    if trail_distance <= 0:
        return None
    if direction == "BUY":
        candidate = current_price - trail_distance
        if candidate > current_stop:
            return candidate
    else:
        candidate = current_price + trail_distance
        if candidate < current_stop:
            return candidate
    return None


class TradeManager:
    """Sync open positions with the database and manage their stops."""

    def __init__(self, client: MT5Client, settings: Settings | None = None) -> None:
        self.client = client
        self.settings = settings or get_settings()
        self.breakeven_trigger_r = 1.0
        self.trail_atr_mult = 1.5

    def sync(self) -> dict[str, int]:
        """Reconcile DB trades with live MT5 positions.

        Marks trades closed when their position no longer exists and records the
        realised profit.
        """
        if not self.settings.enable_execution:
            return {"synced": 0, "closed": 0}

        live = {p.ticket: p for p in self.client.positions_get()}
        closed = 0
        with session_scope() as session:
            for trade in open_trades(session):
                if trade.ticket is None:
                    continue
                pos = live.get(trade.ticket)
                if pos is None:
                    trade.status = "closed"
                    trade.closed_at = utcnow()
                    closed += 1
                else:
                    trade.profit = getattr(pos, "profit", trade.profit)
        return {"synced": len(live), "closed": closed}

    def manage(self) -> int:
        """Apply break-even and trailing-stop logic to open positions.

        Returns the number of stop modifications made.
        """
        if not self.settings.enable_execution:
            return 0

        modifications = 0
        for pos in self.client.positions_get():
            new_sl = self._compute_new_stop(pos)
            if new_sl is not None and self._modify_stop(pos, new_sl):
                modifications += 1
        if modifications:
            logger.info("Trade manager adjusted %d stop(s)", modifications)
        return modifications

    def _compute_new_stop(self, pos: Any) -> float | None:
        mt5 = self.client.raw
        direction = "BUY" if pos.type == mt5.POSITION_TYPE_BUY else "SELL"
        tick = self.client.symbol_tick(pos.symbol)
        price = tick.bid if direction == "BUY" else tick.ask

        # Look up the original stop to derive risk; fall back to current SL.
        initial_stop = pos.sl or price
        with session_scope() as session:
            trade = get_trade_by_ticket(session, pos.ticket)
            if trade and trade.stop_loss:
                initial_stop = trade.stop_loss

        be = breakeven_stop(
            direction, pos.price_open, price, initial_stop, self.breakeven_trigger_r
        )
        # Trailing distance based on the open risk.
        trail_distance = abs(pos.price_open - initial_stop)
        trail = trailing_stop(direction, price, pos.sl or initial_stop, trail_distance)

        candidates = [c for c in (be, trail) if c is not None]
        if not candidates:
            return None
        # Choose the tightest favourable stop.
        if direction == "BUY":
            new_sl = max(candidates)
            if pos.sl and new_sl <= pos.sl:
                return None
        else:
            new_sl = min(candidates)
            if pos.sl and new_sl >= pos.sl:
                return None
        return new_sl

    def _modify_stop(self, pos: Any, new_sl: float) -> bool:
        mt5 = self.client.raw
        request = {
            "action": mt5.TRADE_ACTION_SLTP,
            "symbol": pos.symbol,
            "position": pos.ticket,
            "sl": new_sl,
            "tp": pos.tp,
            "magic": self.settings.magic_number,
        }
        result = self.client.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            logger.warning("Failed to modify SL for ticket %s", pos.ticket)
            return False
        logger.info("Moved SL for ticket %s -> %.5f", pos.ticket, new_sl)
        return True
