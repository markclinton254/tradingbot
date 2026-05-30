"""Application configuration loaded from environment / ``.env``."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Canonical timeframe order, smallest to largest.
ALL_TIMEFRAMES = ["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1"]


class Settings(BaseSettings):
    """Strongly-typed settings sourced from the environment / ``.env`` file."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # MetaTrader 5
    mt5_path: str | None = Field(default=None)
    mt5_login: int | None = Field(default=None)
    mt5_password: str | None = Field(default=None)
    mt5_server: str | None = Field(default=None)
    mt5_timeout_ms: int = Field(default=60000)

    # Database
    db_host: str = Field(default="127.0.0.1")
    db_port: int = Field(default=3306)
    db_user: str = Field(default="tradingbot")
    db_password: str = Field(default="tradingbot")
    db_name: str = Field(default="tradingbot")
    database_url: str | None = Field(default=None)

    # Trading
    symbols: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["XAUUSD", "EURUSD"]
    )
    timeframes: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: list(ALL_TIMEFRAMES)
    )
    history_days: int = Field(default=730)

    # Risk / execution
    risk_percent: float = Field(default=1.0)
    max_open_trades: int = Field(default=5)
    default_deviation: int = Field(default=20)
    magic_number: int = Field(default=990099)
    enable_execution: bool = Field(default=False)

    # Logging
    log_level: str = Field(default="INFO")
    log_dir: str = Field(default="logs")

    @field_validator("symbols", "timeframes", mode="before")
    @classmethod
    def _split_csv(cls, value):
        if isinstance(value, str):
            return [item.strip().upper() for item in value.split(",") if item.strip()]
        return value

    @field_validator("timeframes")
    @classmethod
    def _validate_timeframes(cls, value):
        invalid = [tf for tf in value if tf not in ALL_TIMEFRAMES]
        if invalid:
            raise ValueError(
                f"Invalid timeframes {invalid}; allowed: {ALL_TIMEFRAMES}"
            )
        # Preserve canonical ordering.
        return [tf for tf in ALL_TIMEFRAMES if tf in value]

    @property
    def sqlalchemy_url(self) -> str:
        """Return the SQLAlchemy connection URL for MySQL."""
        if self.database_url:
            return self.database_url
        return (
            f"mysql+pymysql://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}?charset=utf8mb4"
        )

    @property
    def server_url(self) -> str:
        """SQLAlchemy URL pointing at the MySQL server (no database selected)."""
        if self.database_url:
            return self.database_url.rsplit("/", 1)[0]
        return (
            f"mysql+pymysql://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}"
        )


@lru_cache
def get_settings() -> Settings:
    """Return a cached :class:`Settings` instance."""
    return Settings()
