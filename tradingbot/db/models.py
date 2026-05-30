"""SQLAlchemy ORM models for the trading bot.

The schema is portable across MySQL (production) and SQLite (tests). Large free
text payloads (narratives, JSON blobs) use ``Text`` so they fit either backend.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


# BIGINT autoincrement primary key that also works on SQLite (which only
# autoincrements INTEGER PRIMARY KEY columns).
BigIntPK = BigInteger().with_variant(Integer, "sqlite")


class SymbolMap(Base):
    """Mapping between a configured symbol and the actual broker symbol."""

    __tablename__ = "symbol_map"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    configured_symbol: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    broker_symbol: Mapped[str] = mapped_column(String(64), index=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    digits: Mapped[int | None] = mapped_column(Integer, nullable=True)
    point: Mapped[float | None] = mapped_column(Float, nullable=True)
    contract_size: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_step: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class Candle(Base):
    """A single OHLCV bar for a symbol/timeframe."""

    __tablename__ = "candles"
    __table_args__ = (
        UniqueConstraint("symbol", "timeframe", "time", name="uq_candle"),
        Index("ix_candle_symbol_tf_time", "symbol", "timeframe", "time"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    timeframe: Mapped[str] = mapped_column(String(8), index=True)
    time: Mapped[datetime] = mapped_column(DateTime, index=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    tick_volume: Mapped[float] = mapped_column(Float, default=0.0)
    spread: Mapped[int] = mapped_column(Integer, default=0)
    real_volume: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AnalysisReport(Base):
    """A multi-timeframe analysis report for a symbol."""

    __tablename__ = "analysis_reports"
    __table_args__ = (
        Index("ix_analysis_symbol_time", "symbol", "generated_at"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    htf_bias: Mapped[str | None] = mapped_column(String(16), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    narrative: Mapped[str] = mapped_column(Text)
    # JSON-encoded per-timeframe analysis details.
    details_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class Signal(Base):
    """A tradeable signal derived from an analysis report."""

    __tablename__ = "signals"
    __table_args__ = (
        Index("ix_signal_symbol_time", "symbol", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    analysis_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    direction: Mapped[str] = mapped_column(String(8))  # BUY / SELL
    execution_type: Mapped[str] = mapped_column(String(16))  # instant/limit/stop
    entry: Mapped[float] = mapped_column(Float)
    stop_loss: Mapped[float] = mapped_column(Float)
    take_profit: Mapped[float] = mapped_column(Float)
    invalidation: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_reward: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    narrative: Mapped[str] = mapped_column(Text)


class Trade(Base):
    """An executed trade / position tracked from open to close."""

    __tablename__ = "trades"
    __table_args__ = (
        Index("ix_trade_symbol_status", "symbol", "status"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    signal_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    broker_symbol: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ticket: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    order_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    direction: Mapped[str] = mapped_column(String(8))
    volume: Mapped[float] = mapped_column(Float)
    entry_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open/closed/rejected
    opened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    comment: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class JournalEntry(Base):
    """A journal entry reflecting on a closed trade."""

    __tablename__ = "journal_entries"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    trade_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    signal_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)  # win/loss/be
    r_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    review: Mapped[str] = mapped_column(Text)
    improvements: Mapped[str | None] = mapped_column(Text, nullable=True)
