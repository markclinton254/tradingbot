"""Map configured symbols to actual broker symbols.

Brokers frequently decorate instrument names with prefixes/suffixes, e.g. a
configured ``XAUUSD`` may appear as ``XAUUSDc``, ``XAUUSD.m``, ``XAUUSD_i``,
``XAUUSDmicro`` or even ``m.XAUUSD``. This module resolves the configured name
to the best available broker name using normalization and scoring so the rest
of the bot can stay broker-agnostic.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_NON_ALNUM = re.compile(r"[^A-Z0-9]")


def normalize_symbol(symbol: str) -> str:
    """Uppercase and strip every non-alphanumeric character."""
    return _NON_ALNUM.sub("", symbol.upper())


@dataclass(frozen=True)
class SymbolMatch:
    """Result of mapping a configured symbol to a broker symbol."""

    configured: str
    broker: str
    confidence: float
    reason: str


def _score(configured_norm: str, broker_raw: str) -> tuple[float, str]:
    """Return a (confidence, reason) score for a candidate broker symbol."""
    broker_norm = normalize_symbol(broker_raw)
    if not broker_norm or not configured_norm:
        return 0.0, "empty"

    # Exact normalized match (ignoring punctuation/case) is the strongest signal.
    if broker_norm == configured_norm:
        return 1.0, "exact"

    # Suffix decoration: broker == configured + suffix (XAUUSD -> XAUUSDc/.m/micro)
    if broker_norm.startswith(configured_norm):
        suffix = broker_norm[len(configured_norm) :]
        # Shorter suffixes (single broker tag) score higher than long unrelated tails.
        penalty = min(len(suffix) * 0.04, 0.4)
        return round(0.95 - penalty, 4), f"suffix:{suffix}"

    # Prefix decoration: broker == prefix + configured (m.XAUUSD -> mXAUUSD)
    if broker_norm.endswith(configured_norm):
        prefix = broker_norm[: -len(configured_norm)]
        penalty = min(len(prefix) * 0.05, 0.45)
        return round(0.88 - penalty, 4), f"prefix:{prefix}"

    # Configured embedded somewhere in broker name.
    if configured_norm in broker_norm:
        extra = len(broker_norm) - len(configured_norm)
        penalty = min(extra * 0.05, 0.5)
        return round(0.7 - penalty, 4), "contains"

    return 0.0, "no-match"


def best_match(
    configured: str,
    broker_symbols: list[str],
    min_confidence: float = 0.5,
) -> SymbolMatch | None:
    """Return the best broker symbol for ``configured`` or ``None``.

    Args:
        configured: The symbol name as set in configuration (e.g. ``XAUUSD``).
        broker_symbols: All symbol names available from the broker.
        min_confidence: Minimum confidence required to accept a match.
    """
    configured_norm = normalize_symbol(configured)
    best: SymbolMatch | None = None

    for raw in broker_symbols:
        # A literal exact match short-circuits everything.
        if raw == configured:
            return SymbolMatch(configured, raw, 1.0, "literal")

        confidence, reason = _score(configured_norm, raw)
        if confidence <= 0:
            continue
        if best is None or confidence > best.confidence or (
            confidence == best.confidence and len(raw) < len(best.broker)
        ):
            best = SymbolMatch(configured, raw, confidence, reason)

    if best and best.confidence >= min_confidence:
        return best
    return None


def map_symbols(
    configured_symbols: list[str],
    broker_symbols: list[str],
    min_confidence: float = 0.5,
) -> dict[str, SymbolMatch | None]:
    """Map a list of configured symbols to broker symbols."""
    return {
        cfg: best_match(cfg, broker_symbols, min_confidence)
        for cfg in configured_symbols
    }
