"""Execution layer: turn signals into MT5 orders with risk-based sizing."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from tradingbot.config import Settings, get_settings
from tradingbot.db.database import session_scope
from tradingbot.db.repository import save_trade
from tradingbot.logging_config import get_logger
from tradingbot.mt5.client import MT5Client
from tradingbot.signals.generator import SignalProposal
from tradingbot.utils import utcnow

logger = get_logger(__name__)


def position_size(
    balance: float,
    risk_percent: float,
    entry: float,
    stop_loss: float,
    tick_value: float,
    tick_size: float,
    volume_min: float = 0.01,
    volume_step: float = 0.01,
    volume_max: float = 100.0,
) -> float:
    """Compute a risk-based lot size, clamped to broker volume constraints.

    risk_amount = balance * risk_percent / 100
    loss_per_lot = (price_distance / tick_size) * tick_value
    lots = risk_amount / loss_per_lot
    """
    risk_amount = balance * (risk_percent / 100.0)
    distance = abs(entry - stop_loss)
    if distance <= 0 or tick_size <= 0 or tick_value <= 0:
        return volume_min
    loss_per_lot = (distance / tick_size) * tick_value
    if loss_per_lot <= 0:
        return volume_min
    raw = risk_amount / loss_per_lot
    # Round down to the nearest volume step.
    steps = math.floor(raw / volume_step)
    lots = steps * volume_step
    lots = max(volume_min, min(lots, volume_max))
    return round(lots, 2)


@dataclass
class ExecutionResult:
    success: bool
    ticket: int | None
    order_id: int | None
    price: float | None
    volume: float
    retcode: int | None
    comment: str
    trade_id: int | None = None


class Executor:
    """Send orders to MT5 for generated signals."""

    def __init__(self, client: MT5Client, settings: Settings | None = None) -> None:
        self.client = client
        self.settings = settings or get_settings()

    def _order_type(self, direction: str, exec_type: str) -> int:
        mt5 = self.client.raw
        table = {
            ("BUY", "instant"): mt5.ORDER_TYPE_BUY,
            ("SELL", "instant"): mt5.ORDER_TYPE_SELL,
            ("BUY", "limit"): mt5.ORDER_TYPE_BUY_LIMIT,
            ("SELL", "limit"): mt5.ORDER_TYPE_SELL_LIMIT,
            ("BUY", "stop"): mt5.ORDER_TYPE_BUY_STOP,
            ("SELL", "stop"): mt5.ORDER_TYPE_SELL_STOP,
        }
        return table[(direction, exec_type)]

    def _action(self, exec_type: str) -> int:
        mt5 = self.client.raw
        return mt5.TRADE_ACTION_DEAL if exec_type == "instant" else mt5.TRADE_ACTION_PENDING

    def _filling_mode(self, broker_symbol: str) -> int:
        mt5 = self.client.raw
        info = self.client.symbol_info(broker_symbol)
        # Prefer the broker's allowed filling mode; default to IOC.
        filling = getattr(info, "filling_mode", 0)
        if filling & 1:
            return mt5.ORDER_FILLING_FOK
        if filling & 2:
            return mt5.ORDER_FILLING_IOC
        return mt5.ORDER_FILLING_RETURN

    def execute(self, proposal: SignalProposal, signal_id: int | None = None) -> ExecutionResult:
        """Execute a signal proposal, returning the result and recording a trade."""
        if not self.settings.enable_execution:
            logger.info(
                "Execution disabled (dry-run): would place %s %s %s @ %.5f",
                proposal.execution_type,
                proposal.direction,
                proposal.symbol,
                proposal.entry,
            )
            return self._record_dry_run(proposal, signal_id)

        match = self.client.resolve_symbol(proposal.symbol)
        if not match:
            return ExecutionResult(False, None, None, None, 0, None, "symbol unresolved")
        broker = match.broker

        account = self.client.account_info()
        balance = account.balance if account else 0.0
        info = self.client.symbol_info(broker)
        tick_value = getattr(info, "trade_tick_value", 0.0) or 0.0
        tick_size = getattr(info, "trade_tick_size", 0.0) or getattr(info, "point", 0.0)
        volume = position_size(
            balance,
            self.settings.risk_percent,
            proposal.entry,
            proposal.stop_loss,
            tick_value,
            tick_size,
            getattr(info, "volume_min", 0.01) or 0.01,
            getattr(info, "volume_step", 0.01) or 0.01,
            getattr(info, "volume_max", 100.0) or 100.0,
        )

        mt5 = self.client.raw
        tick = self.client.symbol_tick(broker)
        if proposal.execution_type == "instant":
            price = tick.ask if proposal.direction == "BUY" else tick.bid
        else:
            price = proposal.entry

        request: dict[str, Any] = {
            "action": self._action(proposal.execution_type),
            "symbol": broker,
            "volume": volume,
            "type": self._order_type(proposal.direction, proposal.execution_type),
            "price": price,
            "sl": proposal.stop_loss,
            "tp": proposal.take_profit,
            "deviation": self.settings.default_deviation,
            "magic": self.settings.magic_number,
            "comment": "tradingbot",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._filling_mode(broker),
        }

        result = self.client.order_send(request)
        return self._handle_result(result, proposal, broker, volume, price, signal_id)

    def _handle_result(
        self, result: Any, proposal: SignalProposal, broker: str, volume: float,
        price: float, signal_id: int | None,
    ) -> ExecutionResult:
        mt5 = self.client.raw
        if result is None:
            logger.error("order_send returned None: %s", mt5.last_error())
            return ExecutionResult(False, None, None, None, volume, None, "order_send None")

        success = result.retcode == mt5.TRADE_RETCODE_DONE
        ticket = getattr(result, "order", None)
        deal = getattr(result, "deal", None)

        with session_scope() as session:
            trade = save_trade(
                session,
                signal_id=signal_id,
                symbol=proposal.symbol,
                broker_symbol=broker,
                ticket=ticket,
                order_id=deal,
                direction=proposal.direction,
                volume=volume,
                entry_price=price,
                stop_loss=proposal.stop_loss,
                take_profit=proposal.take_profit,
                status="open" if success else "rejected",
                opened_at=utcnow() if success else None,
                comment=getattr(result, "comment", ""),
            )
            trade_id = trade.id

        if success:
            logger.info(
                "Order placed: %s %s %.2f lots ticket=%s",
                proposal.direction, broker, volume, ticket,
            )
        else:
            logger.error(
                "Order rejected: retcode=%s comment=%s",
                result.retcode, getattr(result, "comment", ""),
            )

        return ExecutionResult(
            success=success,
            ticket=ticket,
            order_id=deal,
            price=price,
            volume=volume,
            retcode=result.retcode,
            comment=getattr(result, "comment", ""),
            trade_id=trade_id,
        )

    def _record_dry_run(self, proposal: SignalProposal, signal_id: int | None) -> ExecutionResult:
        with session_scope() as session:
            trade = save_trade(
                session,
                signal_id=signal_id,
                symbol=proposal.symbol,
                broker_symbol=None,
                ticket=None,
                direction=proposal.direction,
                volume=0.0,
                entry_price=proposal.entry,
                stop_loss=proposal.stop_loss,
                take_profit=proposal.take_profit,
                status="dry_run",
                comment="dry-run (execution disabled)",
            )
            trade_id = trade.id
        return ExecutionResult(
            True, None, None, proposal.entry, 0.0, None, "dry-run", trade_id
        )
