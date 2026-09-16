"""Migration database URL selection without configuration side effects."""

from __future__ import annotations

import os
from collections.abc import Mapping


def resolve_migration_url(
    configured_url: str, environment: Mapping[str, str] | None = None
) -> str:
    """Select and normalize the Alembic URL for the installed Psycopg dialect."""
    source = os.environ if environment is None else environment
    override = source.get("CHIPS_TEST_ALEMBIC_DB_URL") or source.get("CHIPS_DB_URL", "")
    selected_url = (
        override
        if override.startswith(("postgresql://", "postgresql+"))
        else configured_url
    )
    if selected_url.startswith("postgresql://"):
        return f"postgresql+psycopg://{selected_url.removeprefix('postgresql://')}"
    return selected_url
