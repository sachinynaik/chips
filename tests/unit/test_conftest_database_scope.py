"""Contracts for keeping the test database opt-in."""

from __future__ import annotations

import importlib.util
import inspect
import os
from pathlib import Path
from unittest.mock import patch


def _load_root_conftest():
    path = Path(__file__).parents[1] / "conftest.py"
    spec = importlib.util.spec_from_file_location("chips_root_conftest", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_database_migrations_are_required_only_by_connection_fixture() -> None:
    conftest = _load_root_conftest()

    assert not hasattr(conftest, "apply_migrations")
    assert "_root_apply_migrations" in inspect.signature(conftest.conn.__wrapped__).parameters


def test_migration_fixture_binds_and_restores_operational_database_url(monkeypatch) -> None:
    """Alembic's environment must see the explicit test URL, never an ambient one."""
    conftest = _load_root_conftest()
    test_url = "postgresql+psycopg://chips:chips@db.example/chips?connect_timeout=5"
    monkeypatch.setenv("CHIPS_DB_URL", "postgresql://ambient/production")
    observed: dict[str, str | None] = {}

    def capture_upgrade(*_args, **_kwargs) -> None:
        observed["operational"] = os.environ.get("CHIPS_DB_URL")
        observed["test_override"] = os.environ.get("CHIPS_TEST_ALEMBIC_DB_URL")

    with patch("alembic.command.upgrade", side_effect=capture_upgrade):
        conftest._root_apply_migrations.__wrapped__(test_url)

    assert observed == {
        "operational": test_url,
        "test_override": test_url,
    }
    assert os.environ["CHIPS_DB_URL"] == "postgresql://ambient/production"
    assert "CHIPS_TEST_ALEMBIC_DB_URL" not in os.environ
