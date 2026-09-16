"""Safety checks for disposable databases used by historical replay."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class ReplayDatabaseTarget:
    """A task-scoped database target safe for replay migrations and harvests."""

    url: str
    database_name: str
    task_id: str


def replay_database_target(url: str, *, task_id: str) -> ReplayDatabaseTarget:
    """Reject shared, non-Postgres, or non-task-scoped database targets."""
    parsed = urlsplit(url)
    if parsed.scheme not in {"postgres", "postgresql"}:
        raise ValueError("replay database target must use Postgres")
    database_name = parsed.path.removeprefix("/")
    if not database_name or "/" in database_name:
        raise ValueError("replay database target must name one database")
    if not database_name.startswith("chips_replay_"):
        raise ValueError("replay database target must use a disposable chips_replay_ database")
    task_slug = re.sub(r"[^a-z0-9]+", "_", task_id.casefold()).strip("_")
    if not task_slug or task_slug not in database_name.casefold():
        raise ValueError("replay database target must be task-scoped")
    return ReplayDatabaseTarget(url=url, database_name=database_name, task_id=task_id)
