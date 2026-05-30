"""Shared pytest fixtures: isolated SQLite database per test."""

from __future__ import annotations

import os

import pytest

from tradingbot import config as config_mod
from tradingbot.db import database as db_mod


@pytest.fixture()
def db(tmp_path, monkeypatch):
    """Provide an isolated SQLite-backed database for a test."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    # Avoid loading the developer's real .env during tests.
    monkeypatch.setattr(
        config_mod.Settings, "model_config",
        {**config_mod.Settings.model_config, "env_file": None},
    )
    config_mod.get_settings.cache_clear()
    db_mod.reset_engine()
    db_mod.init_db()
    yield
    db_mod.reset_engine()
    config_mod.get_settings.cache_clear()
    if os.path.exists(db_file):
        os.remove(db_file)
