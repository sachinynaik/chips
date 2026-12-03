from __future__ import annotations

from pathlib import Path


def test_ci_migration_step_uses_the_bounded_test_alembic_builder() -> None:
    workflow = (
        Path(__file__).parents[2] / ".github" / "workflows" / "ci.yml"
    ).read_text(encoding="utf-8")

    assert "from chips.testing.db_harness import build_test_alembic_config" in workflow
    assert 'command.upgrade(build_test_alembic_config(url), "head")' in workflow
