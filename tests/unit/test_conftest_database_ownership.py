"""Regression tests for session-owned temporary database cleanup."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from chips.testing.db_harness import TestDatabasePlan as _TestDatabasePlan


def _load_conftest():
    path = Path(__file__).resolve().parents[1] / "conftest.py"
    spec = importlib.util.spec_from_file_location("chips_test_conftest", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_root_database_fixture_drops_only_the_database_it_created():
    conftest = _load_conftest()
    plan = _TestDatabasePlan(mode="root", root_url="postgresql://root/postgres")

    with (
        patch.object(conftest, "create_temporary_database", return_value=("chips_test_owned", "postgresql://root/chips_test_owned")),
        patch.object(conftest, "drop_temporary_database") as drop_database,
    ):
        fixture = conftest._temp_db.__wrapped__(plan)
        assert next(fixture)["name"] == "chips_test_owned"
        fixture.close()

    assert not hasattr(conftest, "cleanup_temporary_databases")
    drop_database.assert_called_once_with("postgresql://root/postgres", "chips_test_owned")


def test_clear_cortex_test_data_truncates_only_application_tables():
    conftest = _load_conftest()
    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = [
        ("public.cortex_briefs",),
        ("public.cortex_brief_outcomes",),
    ]

    conftest._clear_cortex_test_data(connection)

    assert "information_schema.tables" in connection.execute.call_args_list[0].args[0]
    assert connection.execute.call_args_list[1].args[0] == (
        "TRUNCATE TABLE public.cortex_briefs, public.cortex_brief_outcomes "
        "RESTART IDENTITY CASCADE"
    )
    connection.commit.assert_called_once()


def test_enabled_container_fixture_rejects_an_absent_started_container(monkeypatch):
    conftest = _load_conftest()
    monkeypatch.setenv("CHIPS_TEST_ENABLE_CONTAINERS", "1")
    plan = _TestDatabasePlan(mode="container")

    with (
        patch.object(conftest, "can_start_container_backend", return_value=True),
        patch.object(conftest, "start_test_postgres_container", return_value=None),
    ):
        fixture = conftest._container.__wrapped__(plan)
        with pytest.raises(RuntimeError, match="container backend disappeared"):
            next(fixture)
