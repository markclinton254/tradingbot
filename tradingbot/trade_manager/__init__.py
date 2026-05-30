"""Trade management layer."""

from tradingbot.trade_manager.manager import (
    TradeManager,
    breakeven_stop,
    trailing_stop,
)

__all__ = ["TradeManager", "breakeven_stop", "trailing_stop"]
