from __future__ import annotations

from pathlib import Path


def test_forward_compiler_provenance_migration_is_additive_and_reversible() -> None:
    migration = Path("migrations/versions/036_add_forward_compiler_provenance.py").read_text(
        encoding="utf-8"
    )

    assert "ALTER TABLE cortex_briefs ADD COLUMN IF NOT EXISTS forward_compiler_revision TEXT" in migration
    assert "ALTER TABLE cortex_briefs DROP COLUMN IF EXISTS forward_compiler_revision" in migration
