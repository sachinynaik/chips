"""Contract tests for the verification artifact migration."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import patch


MIGRATION_PATH = (
    Path(__file__).resolve().parents[2]
    / "migrations"
    / "versions"
    / "029_add_verification_artifacts.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("migration_029", MIGRATION_PATH)
    assert spec is not None
    assert spec.loader is not None

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_verification_artifact_migration_declares_revision_chain() -> None:
    migration = _load_migration()

    assert migration.revision == "029"
    assert migration.down_revision == "028"


def test_verification_artifact_migration_creates_append_only_tenant_artifacts() -> None:
    migration = _load_migration()
    statements: list[str] = []

    with patch.object(migration.op, "execute", side_effect=statements.append):
        migration.upgrade()

    sql = "\n".join(statements)

    assert "CREATE TABLE cortex_verification_artifacts" in sql
    assert "payload JSONB NOT NULL" in sql
    assert "PRIMARY KEY (tenant_id, artifact_id)" in sql
    assert "CREATE OR REPLACE FUNCTION chips_reject_verification_artifact_mutation()" in sql
    assert "CREATE TRIGGER cortex_verification_artifacts_append_only" in sql
    assert "BEFORE UPDATE OR DELETE ON cortex_verification_artifacts" in sql
    assert "FOR EACH ROW EXECUTE FUNCTION chips_reject_verification_artifact_mutation()" in sql


def test_verification_artifact_migration_downgrade_removes_trigger_before_table() -> None:
    migration = _load_migration()
    statements: list[str] = []

    with patch.object(migration.op, "execute", side_effect=statements.append):
        migration.downgrade()

    assert statements == [
        "DROP TRIGGER IF EXISTS cortex_verification_artifacts_append_only "
        "ON cortex_verification_artifacts",
        "DROP FUNCTION IF EXISTS chips_reject_verification_artifact_mutation()",
        "DROP TABLE IF EXISTS cortex_verification_artifacts",
    ]
