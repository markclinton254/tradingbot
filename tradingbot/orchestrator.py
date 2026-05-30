"""Orchestrator wiring every layer into a runnable pipeline."""

from __future__ import annotations

from apscheduler.schedulers.background import BackgroundScheduler

from tradingbot.analysis.engine import AnalysisEngine
from tradingbot.config import Settings, get_settings
from tradingbot.data.collector import DataCollector
from tradingbot.db.database import init_db
from tradingbot.execution.executor import Executor
from tradingbot.journal.journaler import Journaler
from tradingbot.logging_config import get_logger, setup_logging
from tradingbot.mt5.client import MT5Client
from tradingbot.signals.generator import SignalGenerator
from tradingbot.trade_manager.manager import TradeManager

logger = get_logger(__name__)


class Orchestrator:
    """Bootstrap and drive the full trading pipeline."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.client = MT5Client(self.settings)
        self.collector = DataCollector(self.client, self.settings)
        self.engine = AnalysisEngine(self.settings)
        self.signal_gen = SignalGenerator(self.settings)
        self.executor = Executor(self.client, self.settings)
        self.trade_manager = TradeManager(self.client, self.settings)
        self.journaler = Journaler(self.settings)
        self.scheduler = BackgroundScheduler(timezone="UTC")

    # ------------------------------------------------------------------ #
    # Bootstrap
    # ------------------------------------------------------------------ #
    def bootstrap(self, do_backfill: bool = True) -> bool:
        """Initialise DB, connect to MT5, map symbols and backfill history."""
        setup_logging(self.settings.log_level, self.settings.log_dir)
        init_db(self.settings)
        if not self.client.connect():
            logger.error("Unable to connect to MT5 terminal")
            return False
        self.collector.resolve_symbols()
        if do_backfill:
            logger.info("Starting historical backfill (%d days)", self.settings.history_days)
            self.collector.backfill_all()
        return True

    # ------------------------------------------------------------------ #
    # Pipeline steps
    # ------------------------------------------------------------------ #
    def collection_cycle(self) -> None:
        """Collect new candles; when new data arrives, run analysis + signals."""
        results = self.collector.collect_all_increment()
        updated = {s for s, n in results.items() if n > 0}
        if not updated:
            return
        symbols = {key.split(":")[0] for key in updated}
        for symbol in symbols:
            self.analysis_cycle(symbol)

    def analysis_cycle(self, symbol: str) -> None:
        """Run analysis -> signal -> execution for one symbol."""
        result = self.engine.analyze_symbol(symbol)
        proposal = self.signal_gen.generate(result)
        if proposal:
            self.executor.execute(proposal, signal_id=result.report_id)

    def management_cycle(self) -> None:
        """Sync trades, manage stops and journal closed trades."""
        self.trade_manager.sync()
        self.trade_manager.manage()
        self.journaler.journal_closed_trades()

    # ------------------------------------------------------------------ #
    # Scheduler
    # ------------------------------------------------------------------ #
    def run(self) -> None:
        """Start the scheduled live loop (blocks until interrupted)."""
        if not self.bootstrap():
            return
        self.scheduler.add_job(
            self.collection_cycle, "interval", seconds=60, id="collection",
            max_instances=1, coalesce=True,
        )
        self.scheduler.add_job(
            self.management_cycle, "interval", seconds=30, id="management",
            max_instances=1, coalesce=True,
        )
        self.scheduler.start()
        logger.info("Trading bot live loop started. Press Ctrl+C to stop.")
        try:
            import time

            while True:
                time.sleep(1)
        except (KeyboardInterrupt, SystemExit):
            logger.info("Shutting down...")
            self.scheduler.shutdown()
            self.client.shutdown()
