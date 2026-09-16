import importlib.util
from pathlib import Path
from unittest.mock import patch


def _migration_module():
    path = Path("migrations/versions/030_add_memory_embedding_space.py")
    spec = importlib.util.spec_from_file_location("migration_030", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_upgrade_adds_validated_embedding_space_column() -> None:
    migration = _migration_module()

    with patch.object(migration.op, "execute") as execute:
        migration.upgrade()

    assert migration.revision == "030"
    assert migration.down_revision == "029"
    statement = execute.call_args.args[0]
    assert "embedding_space JSONB" in statement
    assert "jsonb_typeof(embedding_space) = 'object'" in statement
    assert "embedding_space IS NULL" in statement


def test_downgrade_removes_only_embedding_space_column() -> None:
    migration = _migration_module()

    with patch.object(migration.op, "execute") as execute:
        migration.downgrade()

    assert execute.call_args.args[0] == (
        "ALTER TABLE cortex_memories DROP COLUMN IF EXISTS embedding_space"
    )
