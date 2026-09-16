from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType


def _migration_module() -> ModuleType:
    path = Path("migrations/versions/031_add_context_brief_snapshot.py")
    spec = importlib.util.spec_from_file_location("migration_031", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Operations:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, statement: str) -> None:
        self.statements.append(statement)


def test_snapshot_migration_is_additive_and_reversible() -> None:
    migration = _migration_module()
    operations = _Operations()
    migration.op = operations

    migration.upgrade()
    upgrade_statements = operations.statements.copy()
    migration.downgrade()

    assert migration.revision == "031"
    assert migration.down_revision == "030"
    assert upgrade_statements == [
        "ALTER TABLE cortex_briefs ADD COLUMN IF NOT EXISTS brief_snapshot JSONB"
    ]
    assert operations.statements[1:] == [
        "ALTER TABLE cortex_briefs DROP COLUMN IF EXISTS brief_snapshot"
    ]
