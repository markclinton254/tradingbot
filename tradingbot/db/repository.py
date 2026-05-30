"""Repository helpers: persistence and querying for all domain entities."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from tradingbot.db.models import (
    AnalysisReport,
    Candle,
    JournalEntry,
    Signal,
    SymbolMap,
    Trade,
)
from tradingbot.logging_config import get_logger

logger = get_logger(__name__)

_CANDLE_COLS = [
    "symbol",
    "timeframe",
    "time",
    "open",
    "high",
    "low",
    "close",
    "tick_volume",
    "spread",
    "real_volume",
]


# --------------------------------------------------------------------------- #
# Candles
# --------------------------------------------------------------------------- #
def upsert_candles(
    session: Session, symbol: str, timeframe: str, df: pd.DataFrame
) -> int:
    """Idempotently insert/update candles from a DataFrame.

    The DataFrame must contain a ``time`` column plus OHLCV fields. Uses the
    dialect-specific ``ON CONFLICT/ON DUPLICATE KEY`` upsert so re-collecting
    overlapping ranges never duplicates rows.

    Returns the number of rows processed.
    """
    if df is None or df.empty:
        return 0

    records: list[dict[str, Any]] = []
    for row in df.itertuples(index=False):
        d = row._asdict()
        records.append(
            {
                "symbol": symbol,
                "timeframe": timeframe,
                "time": d["time"],
                "open": float(d["open"]),
                "high": float(d["high"]),
                "low": float(d["low"]),
                "close": float(d["close"]),
                "tick_volume": float(d.get("tick_volume", 0) or 0),
                "spread": int(d.get("spread", 0) or 0),
                "real_volume": float(d.get("real_volume", 0) or 0),
            }
        )

    dialect = session.bind.dialect.name if session.bind else "sqlite"

    if dialect == "mysql":
        stmt = mysql_insert(Candle).values(records)
        stmt = stmt.on_duplicate_key_update(
            open=stmt.inserted.open,
            high=stmt.inserted.high,
            low=stmt.inserted.low,
            close=stmt.inserted.close,
            tick_volume=stmt.inserted.tick_volume,
            spread=stmt.inserted.spread,
            real_volume=stmt.inserted.real_volume,
        )
    else:  # sqlite (tests)
        stmt = sqlite_insert(Candle).values(records)
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol", "timeframe", "time"],
            set_={
                "open": stmt.excluded.open,
                "high": stmt.excluded.high,
                "low": stmt.excluded.low,
                "close": stmt.excluded.close,
                "tick_volume": stmt.excluded.tick_volume,
                "spread": stmt.excluded.spread,
                "real_volume": stmt.excluded.real_volume,
            },
        )
    session.execute(stmt)
    return len(records)


def get_candles(
    session: Session,
    symbol: str,
    timeframe: str,
    limit: int | None = None,
    ascending: bool = True,
) -> pd.DataFrame:
    """Load candles for a symbol/timeframe into a DataFrame indexed by time."""
    stmt = select(Candle).where(
        Candle.symbol == symbol, Candle.timeframe == timeframe
    )
    stmt = stmt.order_by(Candle.time.desc() if not ascending else Candle.time.asc())
    if limit:
        stmt = stmt.order_by(Candle.time.desc()).limit(limit)
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return pd.DataFrame(columns=_CANDLE_COLS)
    data = [
        {
            "symbol": r.symbol,
            "timeframe": r.timeframe,
            "time": r.time,
            "open": r.open,
            "high": r.high,
            "low": r.low,
            "close": r.close,
            "tick_volume": r.tick_volume,
            "spread": r.spread,
            "real_volume": r.real_volume,
        }
        for r in rows
    ]
    df = pd.DataFrame(data)
    df = df.sort_values("time").reset_index(drop=True)
    return df


def latest_candle_time(
    session: Session, symbol: str, timeframe: str
) -> datetime | None:
    """Return the most recent candle time for a symbol/timeframe, or None."""
    stmt = select(func.max(Candle.time)).where(
        Candle.symbol == symbol, Candle.timeframe == timeframe
    )
    return session.execute(stmt).scalar_one_or_none()


def candle_count(session: Session, symbol: str, timeframe: str) -> int:
    """Return the number of stored candles for a symbol/timeframe."""
    stmt = select(func.count()).select_from(Candle).where(
        Candle.symbol == symbol, Candle.timeframe == timeframe
    )
    return int(session.execute(stmt).scalar_one())


# --------------------------------------------------------------------------- #
# Symbol map
# --------------------------------------------------------------------------- #
def upsert_symbol_map(session: Session, **fields: Any) -> SymbolMap:
    """Insert or update a symbol mapping keyed on ``configured_symbol``."""
    configured = fields["configured_symbol"]
    existing = session.execute(
        select(SymbolMap).where(SymbolMap.configured_symbol == configured)
    ).scalar_one_or_none()
    if existing:
        for k, v in fields.items():
            setattr(existing, k, v)
        return existing
    obj = SymbolMap(**fields)
    session.add(obj)
    return obj


def get_symbol_map(session: Session, configured_symbol: str) -> SymbolMap | None:
    return session.execute(
        select(SymbolMap).where(SymbolMap.configured_symbol == configured_symbol)
    ).scalar_one_or_none()


# --------------------------------------------------------------------------- #
# Analysis reports
# --------------------------------------------------------------------------- #
def save_analysis(
    session: Session,
    symbol: str,
    htf_bias: str | None,
    confidence: float | None,
    narrative: str,
    details: dict[str, Any] | None = None,
) -> AnalysisReport:
    report = AnalysisReport(
        symbol=symbol,
        htf_bias=htf_bias,
        confidence=confidence,
        narrative=narrative,
        details_json=json.dumps(details, default=str) if details else None,
    )
    session.add(report)
    session.flush()
    return report


def latest_analysis(session: Session, symbol: str) -> AnalysisReport | None:
    return session.execute(
        select(AnalysisReport)
        .where(AnalysisReport.symbol == symbol)
        .order_by(AnalysisReport.generated_at.desc())
        .limit(1)
    ).scalar_one_or_none()


# --------------------------------------------------------------------------- #
# Signals
# --------------------------------------------------------------------------- #
def save_signal(session: Session, **fields: Any) -> Signal:
    sig = Signal(**fields)
    session.add(sig)
    session.flush()
    return sig


def pending_signals(session: Session) -> list[Signal]:
    return list(
        session.execute(
            select(Signal).where(Signal.status == "pending")
        ).scalars().all()
    )


# --------------------------------------------------------------------------- #
# Trades
# --------------------------------------------------------------------------- #
def save_trade(session: Session, **fields: Any) -> Trade:
    trade = Trade(**fields)
    session.add(trade)
    session.flush()
    return trade


def open_trades(session: Session) -> list[Trade]:
    return list(
        session.execute(
            select(Trade).where(Trade.status == "open")
        ).scalars().all()
    )


def get_trade_by_ticket(session: Session, ticket: int) -> Trade | None:
    return session.execute(
        select(Trade).where(Trade.ticket == ticket)
    ).scalar_one_or_none()


# --------------------------------------------------------------------------- #
# Journal
# --------------------------------------------------------------------------- #
def save_journal(session: Session, **fields: Any) -> JournalEntry:
    entry = JournalEntry(**fields)
    session.add(entry)
    session.flush()
    return entry
