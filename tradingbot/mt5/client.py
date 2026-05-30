"""Thin wrapper around the MetaTrader5 terminal API.

The ``MetaTrader5`` package is imported lazily so that the rest of the bot
(database, analysis, signals, journaling) imports and runs on any platform —
only methods that actually talk to the terminal require the package and a
running Windows MT5 instance.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

import pandas as pd

from tradingbot.config import Settings, get_settings
from tradingbot.logging_config import get_logger
from tradingbot.mt5.symbol_mapper import SymbolMatch, best_match

if TYPE_CHECKING:  # pragma: no cover
    pass

logger = get_logger(__name__)

# Map our timeframe strings to MetaTrader5 timeframe constants (resolved lazily).
_TF_CONST_NAMES = {
    "M1": "TIMEFRAME_M1",
    "M5": "TIMEFRAME_M5",
    "M15": "TIMEFRAME_M15",
    "M30": "TIMEFRAME_M30",
    "H1": "TIMEFRAME_H1",
    "H4": "TIMEFRAME_H4",
    "D1": "TIMEFRAME_D1",
    "W1": "TIMEFRAME_W1",
}

# Minutes per timeframe, used for chunking historical requests and gap checks.
TF_MINUTES = {
    "M1": 1,
    "M5": 5,
    "M15": 15,
    "M30": 30,
    "H1": 60,
    "H4": 240,
    "D1": 1440,
    "W1": 10080,
}


def _import_mt5():
    """Import and return the MetaTrader5 module, with a helpful error if missing."""
    try:
        import MetaTrader5 as mt5  # type: ignore
    except ImportError as exc:  # pragma: no cover - platform dependent
        raise RuntimeError(
            "The 'MetaTrader5' package is required for live terminal access. "
            "Install it on a Windows machine with the MT5 terminal: "
            "pip install MetaTrader5"
        ) from exc
    return mt5


@dataclass
class AccountInfo:
    """Subset of MT5 account fields we care about."""

    login: int
    server: str
    name: str
    currency: str
    balance: float
    equity: float
    margin: float
    margin_free: float
    leverage: int


class MT5Client:
    """Connection wrapper exposing account, symbol and rate access."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._mt5: Any = None
        self._connected = False
        self._symbol_cache: dict[str, str] = {}

    # ------------------------------------------------------------------ #
    # Connection lifecycle
    # ------------------------------------------------------------------ #
    def connect(self) -> bool:
        """Initialise and log in to the MT5 terminal."""
        mt5 = _import_mt5()
        self._mt5 = mt5

        init_kwargs: dict[str, Any] = {"timeout": self.settings.mt5_timeout_ms}
        if self.settings.mt5_path:
            init_kwargs["path"] = self.settings.mt5_path
        if self.settings.mt5_login:
            init_kwargs["login"] = self.settings.mt5_login
        if self.settings.mt5_password:
            init_kwargs["password"] = self.settings.mt5_password
        if self.settings.mt5_server:
            init_kwargs["server"] = self.settings.mt5_server

        if not mt5.initialize(**init_kwargs):
            logger.error("MT5 initialize() failed: %s", mt5.last_error())
            return False

        # Explicit login when credentials provided (initialize may already do it).
        if self.settings.mt5_login and self.settings.mt5_password:
            ok = mt5.login(
                self.settings.mt5_login,
                password=self.settings.mt5_password,
                server=self.settings.mt5_server,
            )
            if not ok:
                logger.error("MT5 login() failed: %s", mt5.last_error())
                return False

        self._connected = True
        info = self.account_info()
        if info:
            logger.info(
                "Connected to MT5: login=%s server=%s balance=%.2f %s",
                info.login,
                info.server,
                info.balance,
                info.currency,
            )
        return True

    def shutdown(self) -> None:
        """Shut down the terminal connection."""
        if self._mt5 and self._connected:
            self._mt5.shutdown()
            self._connected = False

    def __enter__(self) -> MT5Client:
        self.connect()
        return self

    def __exit__(self, *exc: object) -> None:
        self.shutdown()

    @property
    def connected(self) -> bool:
        return self._connected

    # ------------------------------------------------------------------ #
    # Account / symbols
    # ------------------------------------------------------------------ #
    def account_info(self) -> AccountInfo | None:
        """Return the connected account's info."""
        raw = self._mt5.account_info()
        if raw is None:
            return None
        return AccountInfo(
            login=raw.login,
            server=raw.server,
            name=raw.name,
            currency=raw.currency,
            balance=raw.balance,
            equity=raw.equity,
            margin=raw.margin,
            margin_free=raw.margin_free,
            leverage=raw.leverage,
        )

    def list_symbols(self) -> list[str]:
        """Return all broker symbol names."""
        symbols = self._mt5.symbols_get()
        return [s.name for s in symbols] if symbols else []

    def symbol_info(self, broker_symbol: str) -> Any:
        """Return raw MT5 symbol info for a broker symbol."""
        return self._mt5.symbol_info(broker_symbol)

    def ensure_symbol_selected(self, broker_symbol: str) -> bool:
        """Make sure the symbol is visible in Market Watch so rates are available."""
        info = self._mt5.symbol_info(broker_symbol)
        if info is None:
            return False
        if not info.visible:
            return bool(self._mt5.symbol_select(broker_symbol, True))
        return True

    def resolve_symbol(self, configured: str) -> SymbolMatch | None:
        """Resolve a configured symbol to a broker symbol (cached)."""
        if configured in self._symbol_cache:
            return SymbolMatch(
                configured, self._symbol_cache[configured], 1.0, "cached"
            )
        match = best_match(configured, self.list_symbols())
        if match:
            self._symbol_cache[configured] = match.broker
            self.ensure_symbol_selected(match.broker)
        return match

    # ------------------------------------------------------------------ #
    # Rates
    # ------------------------------------------------------------------ #
    def _tf_const(self, timeframe: str) -> int:
        name = _TF_CONST_NAMES.get(timeframe)
        if name is None:
            raise ValueError(f"Unsupported timeframe: {timeframe}")
        return getattr(self._mt5, name)

    def copy_rates_range(
        self,
        broker_symbol: str,
        timeframe: str,
        date_from: datetime,
        date_to: datetime,
    ) -> pd.DataFrame:
        """Fetch candles in a date range as a cleaned DataFrame."""
        self.ensure_symbol_selected(broker_symbol)
        rates = self._mt5.copy_rates_range(
            broker_symbol, self._tf_const(timeframe), date_from, date_to
        )
        return self._rates_to_df(rates)

    def copy_rates_from(
        self, broker_symbol: str, timeframe: str, date_from: datetime, count: int
    ) -> pd.DataFrame:
        """Fetch ``count`` candles starting at ``date_from``."""
        self.ensure_symbol_selected(broker_symbol)
        rates = self._mt5.copy_rates_from(
            broker_symbol, self._tf_const(timeframe), date_from, count
        )
        return self._rates_to_df(rates)

    def copy_rates_latest(
        self, broker_symbol: str, timeframe: str, count: int
    ) -> pd.DataFrame:
        """Fetch the most recent ``count`` candles."""
        self.ensure_symbol_selected(broker_symbol)
        rates = self._mt5.copy_rates_from_pos(
            broker_symbol, self._tf_const(timeframe), 0, count
        )
        return self._rates_to_df(rates)

    @staticmethod
    def _rates_to_df(rates: Any) -> pd.DataFrame:
        cols = ["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]
        if rates is None or len(rates) == 0:
            return pd.DataFrame(columns=cols)
        df = pd.DataFrame(rates)
        # MT5 returns POSIX seconds (UTC) for the 'time' field.
        df["time"] = pd.to_datetime(df["time"], unit="s", utc=True).dt.tz_localize(None)
        for c in cols:
            if c not in df.columns:
                df[c] = 0
        return df[cols]

    # ------------------------------------------------------------------ #
    # Trading primitives (used by execution / trade-manager layers)
    # ------------------------------------------------------------------ #
    def symbol_tick(self, broker_symbol: str) -> Any:
        return self._mt5.symbol_info_tick(broker_symbol)

    def positions_get(self, broker_symbol: str | None = None) -> list[Any]:
        res = (
            self._mt5.positions_get(symbol=broker_symbol)
            if broker_symbol
            else self._mt5.positions_get()
        )
        return list(res) if res else []

    def order_send(self, request: dict[str, Any]) -> Any:
        """Send an order request to the terminal."""
        return self._mt5.order_send(request)

    @property
    def raw(self) -> Any:
        """Direct access to the underlying MetaTrader5 module (advanced use)."""
        return self._mt5


def chunked_ranges(
    date_from: datetime, date_to: datetime, timeframe: str, max_bars: int = 90000
) -> list[tuple[datetime, datetime]]:
    """Split a [from, to] range into chunks bounded by ``max_bars`` per request.

    MT5 limits the number of bars returned per call; large M1 backfills must be
    fetched in pieces.
    """
    minutes = TF_MINUTES[timeframe]
    span = timedelta(minutes=minutes * max_bars)
    ranges: list[tuple[datetime, datetime]] = []
    start = date_from
    while start < date_to:
        end = min(start + span, date_to)
        ranges.append((start, end))
        start = end
    return ranges
