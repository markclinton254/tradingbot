"""Modular MetaTrader 5 trading bot.

Layers:
    mt5            - terminal connection and broker symbol mapping
    data           - historical + live OHLCV collection and cleaning
    analysis       - SMC / ICT / technical multi-timeframe analysis
    signals        - tradeable signal generation with narrative
    execution      - order execution against MT5
    trade_manager  - open-position management (SL/TP/trailing/break-even)
    journal        - trade journaling and improvement commentary
"""

__version__ = "0.1.0"
