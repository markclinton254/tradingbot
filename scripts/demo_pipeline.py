"""End-to-end pipeline demo using synthetic data (no MT5 terminal required).

Seeds synthetic candles into the database for the configured symbols/timeframes,
then runs: verification -> analysis (+narrative) -> signal generation ->
dry-run execution -> journaling. Useful for validating the full stack locally.

Run: ``python -m scripts.demo_pipeline``
"""

from __future__ import annotations

from scripts.synthetic import generate_ohlcv
from scripts.verify_data import verify
from tradingbot.analysis.engine import AnalysisEngine
from tradingbot.config import get_settings
from tradingbot.data.cleaner import clean_candles
from tradingbot.db.database import init_db, session_scope
from tradingbot.db.repository import save_trade, upsert_candles, upsert_symbol_map
from tradingbot.journal.journaler import Journaler
from tradingbot.logging_config import setup_logging
from tradingbot.signals.generator import SignalGenerator

# Per-timeframe candle counts and trend strengths to create varied structure.
TF_PROFILE = {
    "M1": (1500, 0.2),
    "M5": (1200, 0.3),
    "M15": (1000, 0.5),
    "M30": (800, 0.6),
    "H1": (700, 0.8),
    "H4": (500, 1.2),
    "D1": (400, 2.0),
    "W1": (200, 4.0),
}


def seed() -> None:
    settings = get_settings()
    for i, symbol in enumerate(settings.symbols):
        with session_scope() as s:
            upsert_symbol_map(
                s, configured_symbol=symbol, broker_symbol=f"{symbol}c",
                confidence=0.95, digits=2, point=0.01,
            )
        for tf in settings.timeframes:
            n, trend = TF_PROFILE.get(tf, (500, 0.5))
            # Alternate bias per symbol so we exercise both BUY and SELL paths.
            direction = trend if i % 2 == 0 else -trend
            df = generate_ohlcv(n=n, timeframe=tf, trend=direction, seed=100 + i)
            df = clean_candles(df, tf)
            with session_scope() as s:
                upsert_candles(s, symbol, tf, df)
        print(f"Seeded {symbol} across {len(settings.timeframes)} timeframes")


def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_dir)
    init_db()

    print("\n========== 1. SEED SYNTHETIC DATA ==========")
    seed()

    print("\n========== 2. VERIFY DATA IN DATABASE ==========")
    verify()

    print("\n========== 3. ANALYSIS + NARRATIVE ==========")
    engine = AnalysisEngine()
    gen = SignalGenerator()
    for symbol in settings.symbols:
        result = engine.analyze_symbol(symbol)
        print("\n" + result.narrative)

        print("\n========== 4. SIGNAL GENERATION ==========")
        proposal = gen.generate(result)
        if proposal:
            print(proposal.narrative)
            # Simulate a closed trade so journaling has something to review.
            with session_scope() as s:
                exit_price = proposal.take_profit
                save_trade(
                    s,
                    signal_id=None,
                    symbol=symbol,
                    direction=proposal.direction,
                    volume=0.1,
                    entry_price=proposal.entry,
                    stop_loss=proposal.stop_loss,
                    take_profit=proposal.take_profit,
                    exit_price=exit_price,
                    profit=abs(exit_price - proposal.entry) * 10,
                    status="closed",
                )
        else:
            print(f"(no tradeable signal for {symbol})")

    print("\n========== 5. JOURNALING ==========")
    created = Journaler().journal_closed_trades()
    print(f"Created {created} journal entries.")


if __name__ == "__main__":
    main()
