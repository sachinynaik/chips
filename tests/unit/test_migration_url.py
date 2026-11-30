from __future__ import annotations

import ast
from pathlib import Path

from chips.ops.migration_url import resolve_migration_url


PLACEHOLDER = "driver://user:pass@localhost/dbname"  # alembic.ini default


def test_explicit_configured_url_beats_ambient_operational_url() -> None:
    """H3: a caller-named database must never be swapped for CHIPS_DB_URL."""
    assert resolve_migration_url(
        "postgresql://configured", {"CHIPS_DB_URL": "postgresql://ambient"}
    ) == "postgresql+psycopg://configured"


def test_explicit_configured_url_beats_ambient_test_override() -> None:
    assert resolve_migration_url(
        "postgresql://configured",
        {"CHIPS_TEST_ALEMBIC_DB_URL": "postgresql://test-override"},
    ) == "postgresql+psycopg://configured"


def test_placeholder_uses_test_override_before_operational_url() -> None:
    assert resolve_migration_url(
        PLACEHOLDER,
        {"CHIPS_TEST_ALEMBIC_DB_URL": "postgresql://test", "CHIPS_DB_URL": "postgresql://ops"},
    ) == "postgresql+psycopg://test"


def test_placeholder_uses_operational_url() -> None:
    assert resolve_migration_url(
        PLACEHOLDER, {"CHIPS_DB_URL": "postgresql://ops"}
    ) == "postgresql+psycopg://ops"


def test_resolve_migration_url_returns_configured_value_without_override() -> None:
    configured = "postgresql://configured"
    assert resolve_migration_url(configured, {}) == "postgresql+psycopg://configured"


def test_placeholder_ignores_empty_and_non_url_environment_values() -> None:
    assert resolve_migration_url(PLACEHOLDER, {"CHIPS_DB_URL": ""}) == PLACEHOLDER
    assert resolve_migration_url(PLACEHOLDER, {"CHIPS_DB_URL": "?connect_timeout=5"}) == PLACEHOLDER


def test_resolve_migration_url_uses_supplied_environment_over_process_state(
    monkeypatch,
) -> None:
    monkeypatch.setenv("CHIPS_DB_URL", "postgresql://ambient")
    assert resolve_migration_url(
        PLACEHOLDER, {"CHIPS_DB_URL": "postgresql://explicit"}
    ) == "postgresql+psycopg://explicit"


def test_resolve_migration_url_preserves_explicit_psycopg_driver() -> None:
    configured = "postgresql+psycopg://configured"
    assert resolve_migration_url(configured, {}) == configured


def test_resolve_migration_url_preserves_unrelated_explicit_driver() -> None:
    configured = "postgresql+asyncpg://configured"
    assert resolve_migration_url(configured, {}) == configured


def test_migration_environment_resolves_url_in_offline_and_online_paths() -> None:
    tree = ast.parse(Path("migrations/env.py").read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }

    for name in ("run_migrations_offline", "run_migrations_online"):
        calls = [
            node
            for node in ast.walk(functions[name])
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "resolve_migration_url"
        ]
        assert len(calls) == 1


def test_migration_environment_uses_resolved_url_directly_for_online_engine() -> None:
    source = Path("migrations/env.py").read_text(encoding="utf-8")

    assert "create_engine(" in source
    assert "engine_from_config(" not in source
