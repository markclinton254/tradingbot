"""Verify collected candle data straight from MySQL.

Prints, per configured symbol/timeframe: row count, first/last candle time and a
count of detected gaps. Run with ``python -m scripts.verify_data`` or
``tradingbot verify-data``.
"""

from __future__ import annotations

from tradingbot.config import get_settings
from tradingbot.data.cleaner import detect_gaps
from tradingbot.db.database import session_scope
from tradingbot.db.repository import candle_count, get_candles, latest_candle_time
from tradingbot.logging_config import get_logger, setup_logging

logger = get_logger(__name__)


def verify() -> dict[str, dict]:
    """Return and print a verification summary for all configured symbols."""
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_dir)
    summary: dict[str, dict] = {}

    header = f"{'SYMBOL':<12}{'TF':<6}{'ROWS':>10}{'FIRST':>22}{'LAST':>22}{'GAPS':>7}"
    print(header)
    print("-" * len(header))

    for symbol in settings.symbols:
        for tf in settings.timeframes:
            with session_scope() as session:
                count = candle_count(session, symbol, tf)
                last = latest_candle_time(session, symbol, tf)
                df = get_candles(session, symbol, tf)
            first = df["time"].iloc[0] if not df.empty else None
            gaps = detect_gaps(df, tf) if not df.empty else []
            key = f"{symbol}:{tf}"
            summary[key] = {
                "rows": count,
                "first": str(first) if first is not None else None,
                "last": str(last) if last is not None else None,
                "gaps": len(gaps),
            }
            print(
                f"{symbol:<12}{tf:<6}{count:>10}"
                f"{str(first):>22}{str(last):>22}{len(gaps):>7}"
            )

    total = sum(v["rows"] for v in summary.values())
    print("-" * len(header))
    print(f"Total candles stored: {total}")
    return summary


if __name__ == "__main__":
    verify()
