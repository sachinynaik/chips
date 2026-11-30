"""Migration database URL selection without configuration side effects."""

from __future__ import annotations

import os
from collections.abc import Mapping

_POSTGRES = ("postgresql://", "postgresql+")


def resolve_migration_url(
    configured_url: str, environment: Mapping[str, str] | None = None
) -> str:
    """Select and normalize the Alembic URL for the installed Psycopg dialect.

    A caller-configured PostgreSQL URL always wins (H3): an ambient
    ``CHIPS_DB_URL`` must never redirect a migration aimed at another
    database. Environment URLs apply only when the configuration still holds
    alembic.ini's ``driver://`` placeholder; the test override comes first.
    """
    source = os.environ if environment is None else environment
    selected_url = configured_url
    if not configured_url.startswith(_POSTGRES):
        for key in ("CHIPS_TEST_ALEMBIC_DB_URL", "CHIPS_DB_URL"):
            candidate = source.get(key, "")
            if candidate.startswith(_POSTGRES):
                selected_url = candidate
                break
    if selected_url.startswith("postgresql://"):
        return f"postgresql+psycopg://{selected_url.removeprefix('postgresql://')}"
    return selected_url
