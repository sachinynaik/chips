"""Run alembic migrations against a target database without editing alembic.ini.

alembic.ini keeps a checked-in placeholder `sqlalchemy.url`. This builds the Config
in memory and sets the URL there; an explicitly set URL always wins in
migrations/env.py (environment URLs only replace the placeholder; see
chips.ops.migration_url).
"""

from __future__ import annotations

import os

from alembic import command
from alembic.config import Config


def build_alembic_config(database_url: str, ini_path: str = "alembic.ini") -> Config:
    cfg = Config(ini_path)
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def main() -> None:
    database_url = os.environ["DATABASE_URL"]
    command.upgrade(build_alembic_config(database_url), "head")


if __name__ == "__main__":
    main()
