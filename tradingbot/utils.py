"""Small shared utilities."""

from __future__ import annotations

from datetime import datetime, timezone


def utcnow() -> datetime:
    """Return the current UTC time as a naive datetime (DB-friendly)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
