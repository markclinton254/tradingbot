"""Command-line entry point for the trading bot."""

from __future__ import annotations

import argparse

from tradingbot.config import get_settings
from tradingbot.db.database import init_db
from tradingbot.logging_config import get_logger, setup_logging

logger = get_logger(__name__)


def _cmd_init_db(_args: argparse.Namespace) -> None:
    init_db()
    logger.info("Database initialised.")


def _cmd_backfill(args: argparse.Namespace) -> None:
    from tradingbot.data.collector import DataCollector
    from tradingbot.mt5.client import MT5Client

    init_db()
    client = MT5Client()
    if not client.connect():
        logger.error("Could not connect to MT5; aborting backfill.")
        return
    collector = DataCollector(client)
    collector.resolve_symbols()
    results = collector.backfill_all(history_days=args.days)
    for key, count in results.items():
        logger.info("  %s: %d candles", key, count)
    client.shutdown()


def _cmd_analyze(args: argparse.Namespace) -> None:
    from tradingbot.analysis.engine import AnalysisEngine
    from tradingbot.signals.generator import SignalGenerator

    init_db()
    engine = AnalysisEngine()
    gen = SignalGenerator()
    symbols = [args.symbol] if args.symbol else get_settings().symbols
    for symbol in symbols:
        result = engine.analyze_symbol(symbol)
        print("\n" + result.narrative)
        proposal = gen.generate(result)
        if proposal:
            print("\n--- SIGNAL ---\n" + proposal.narrative)
        else:
            print("\n(no tradeable signal)")


def _cmd_verify_data(_args: argparse.Namespace) -> None:
    from scripts.verify_data import verify

    verify()


def _cmd_run(_args: argparse.Namespace) -> None:
    from tradingbot.orchestrator import Orchestrator

    Orchestrator().run()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tradingbot", description="MT5 trading bot")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Create database and tables").set_defaults(
        func=_cmd_init_db
    )

    p_back = sub.add_parser("backfill", help="Backfill historical candles")
    p_back.add_argument("--days", type=int, default=None, help="History window in days")
    p_back.set_defaults(func=_cmd_backfill)

    p_an = sub.add_parser("analyze", help="Run analysis and signal generation")
    p_an.add_argument("--symbol", type=str, default=None, help="Single symbol to analyze")
    p_an.set_defaults(func=_cmd_analyze)

    sub.add_parser("verify-data", help="Verify stored candle data in MySQL").set_defaults(
        func=_cmd_verify_data
    )

    sub.add_parser("run", help="Run the live trading loop").set_defaults(func=_cmd_run)
    return parser


def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_dir)
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
