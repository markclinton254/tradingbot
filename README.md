# tradingbot

A modular **MetaTrader 5 (MT5)** trading bot in Python with a MySQL backend. It
covers the full pipeline from data collection to journaling, organised into eight
independent layers:

| # | Layer | Module | What it does |
|---|-------|--------|--------------|
| 1 | Connection + symbol mapping | `tradingbot/mt5/` | Connects to a local MT5 terminal, reads account info & symbols, and **maps configured symbols to broker symbols** (e.g. `XAUUSD` → `XAUUSDc`, `XAUUSD.m`, `m.XAUUSD`). |
| 2 | Data collection + cleaning | `tradingbot/data/` | Backfills **2 years** of history and collects **every new closed candle** across `M1, M5, M15, M30, H1, H4, D1, W1`, cleans/validates it, and stores it in MySQL. |
| 3 | Data verification | `scripts/verify_data.py` | Confirms stored candle data directly from MySQL (row counts, time ranges, gaps). |
| 4 | Analysis | `tradingbot/analysis/` | Runs **SMC + ICT + technical** analysis per timeframe, then a **multi-timeframe** synthesis, and saves a **narrative report**. |
| 5 | Signal generation | `tradingbot/signals/` | Produces tradeable signals with direction, entry, SL, TP, **execution type (instant/limit/stop)**, **invalidation level**, R:R and a **narrative explaining why**. |
| 6 | Execution | `tradingbot/execution/` | Sizes positions by risk % and sends orders to MT5. |
| 7 | Trade management | `tradingbot/trade_manager/` | Manages open trades: break-even, trailing stops, SL/TP enforcement. |
| 8 | Journaling | `tradingbot/journal/` | Reviews closed trades, computes R-multiples and **comments on what to improve**. |

> **Platform note:** The `MetaTrader5` Python package only runs on **Windows**
> with the MT5 terminal installed. This bot is built to run on that machine. The
> MT5 layer is imported lazily and isolated behind a small interface, so the DB,
> analysis, signal, trade-management and journaling layers run and are tested on
> any platform (including Linux/CI) using synthetic data.

## Architecture

```
                +-------------------+
                |   MT5 terminal    |
                +---------+---------+
                          |  (1) connect / symbols / rates
                +---------v---------+
                |  mt5.MT5Client    |---- symbol_mapper (XAUUSD -> XAUUSDc)
                +---------+---------+
                          | (2) collect + clean
                +---------v---------+        +-------------------+
                | data.DataCollector|------> |      MySQL        | (3) verify_data
                +---------+---------+        +---------+---------+
                          | (4) analyze              ^
                +---------v---------+                 |
                | analysis.Engine   |  SMC/ICT/tech + MTF + narrative
                +---------+---------+
                          | (5) generate
                +---------v---------+
                | signals.Generator |  entry/SL/TP/type/invalidation + why
                +---------+---------+
                          | (6) execute
                +---------v---------+   (7) manage     (8) journal
                | execution.Executor| -> trade_manager -> journal
                +-------------------+
```

The `Orchestrator` (`tradingbot/orchestrator.py`) wires all layers together and
runs them on a schedule (APScheduler).

## Requirements

- Python 3.10+
- MySQL 5.7+/8.0 (or MariaDB 10.x)
- For live trading: Windows + MetaTrader 5 terminal + `pip install MetaTrader5`

## Setup

```bash
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"          # add ".[mt5]" on Windows for the MetaTrader5 package
cp .env.example .env             # then edit credentials & symbols
```

Configure `.env` (see `.env.example`): MT5 login/server, MySQL connection,
`SYMBOLS`, `TIMEFRAMES`, `HISTORY_DAYS`, risk settings and `ENABLE_EXECUTION`.

## Usage

```bash
tradingbot init-db            # create database + tables
tradingbot backfill           # 2-year historical backfill (uses HISTORY_DAYS)
tradingbot verify-data        # (3) confirm stored candles in MySQL
tradingbot analyze            # (4,5) analysis + narrative + signal for all symbols
tradingbot analyze --symbol XAUUSD
tradingbot run                # live loop: collect -> analyze -> signal -> execute -> manage -> journal
```

`ENABLE_EXECUTION=false` (default) runs everything in **dry-run** mode — signals
and analysis are produced and stored, but no live orders are sent.

## Try it without MT5 (synthetic data)

You can exercise the whole stack on any platform using generated data:

```bash
tradingbot init-db
python -m scripts.demo_pipeline   # seeds data -> verify -> analyze -> signal -> journal
```

## Database schema

`symbol_map`, `candles`, `analysis_reports`, `signals`, `trades`,
`journal_entries` — defined in `tradingbot/db/models.py`. Candles are upserted
idempotently on `(symbol, timeframe, time)`.

## Testing & linting

```bash
pytest          # unit + integration tests (SQLite-backed, no MT5 needed)
ruff check .    # lint
```

## Disclaimer

This software is for educational purposes only and is **not financial advice**.
Trading leveraged instruments carries substantial risk. Test thoroughly on a
demo account before risking real capital.
