"""Provision isolated pre-fix evidence using existing migration and harvest paths."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
import subprocess
from typing import Protocol

from alembic import command
from sqlalchemy import create_engine, text

from chips.evaluation.environment import ReplayDatabaseTarget, replay_database_target
from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_baseline import ForwardBaseline
from chips.evaluation.replay import HistoricalTask
from chips.harvester.daemon import HarvesterDaemon
from chips.ops.harvest import build_daemon
from chips.ops.migrate import build_alembic_config
from chips.harvester.repository_scope import RepositoryScope


class BackfillDaemon(Protocol):
    def run_once(self, limit: int = 100) -> int: ...


@dataclass(frozen=True)
class ReplayRuntimeConfig:
    database_url: str
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "nomic-embed-text"
    embedding_environment: Mapping[str, str] | None = None
    poll_interval_seconds: int = 60
    backfill_limit: int = 100_000
    repository_id: str | None = None
    tenant_id: str | None = None

    def __post_init__(self) -> None:
        if self.poll_interval_seconds < 1 or self.backfill_limit < 1:
            raise ValueError("poll_interval_seconds and backfill_limit must be positive")
        if self.repository_id is None:
            if self.tenant_id is not None:
                raise ValueError("tenant_id requires an explicit repository_id")
            return
        RepositoryScope.from_values(
            repository_id=self.repository_id,
            tenant_id=self.tenant_id,
        )

    def repository_scope(self) -> RepositoryScope | None:
        if self.repository_id is None:
            return None
        return RepositoryScope.from_values(
            repository_id=self.repository_id,
            tenant_id=self.tenant_id,
        )


@dataclass(frozen=True)
class PreFixEvidence:
    task_id: str
    pre_fix_revision: str
    target: ReplayDatabaseTarget
    worktree: Path
    harvested_count: int


@dataclass(frozen=True)
class ForwardTaskEvidence:
    """Isolated raw evidence harvested from a new task's exact base revision."""

    task_id: str
    base_revision: str
    target: ReplayDatabaseTarget
    worktree: Path
    harvested_count: int


MigrationRunner = Callable[[str], None]
DaemonFactory = Callable[..., BackfillDaemon]
FreshnessChecker = Callable[[str], None]
WorktreeRevisionResolver = Callable[[Path], str]


def _migrate(database_url: str) -> None:
    command.upgrade(build_alembic_config(database_url), "head")


def _assert_database_is_fresh(database_url: str) -> None:
    """Reject replay targets that already contain CHIPS migration or history tables."""
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            existing_table = connection.execute(
                text(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_name = 'alembic_version'
                       OR table_name LIKE 'cortex\\_%' ESCAPE '\\'
                    LIMIT 1
                    """
                )
            ).scalar_one_or_none()
    finally:
        engine.dispose()

    if existing_table is not None:
        raise ValueError(
            f"Replay database must be fresh; found existing CHIPS table {existing_table!r}."
        )


def _daemon_factory(**kwargs: object) -> HarvesterDaemon:
    return build_daemon(**kwargs)  # type: ignore[arg-type]


def _resolve_worktree_revision(worktree: Path) -> str:
    """Read the actual checked-out commit instead of trusting baseline metadata."""
    result = subprocess.run(
        ["git", "-C", str(worktree), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    revision = result.stdout.strip()
    if not revision:
        raise ValueError("forward baseline worktree revision resolver returned an empty revision")
    return revision


def provision_pre_fix_evidence(
    task: HistoricalTask,
    *,
    worktree: Path,
    config: ReplayRuntimeConfig,
    assert_fresh: FreshnessChecker = _assert_database_is_fresh,
    migrate: MigrationRunner = _migrate,
    daemon_factory: DaemonFactory = _daemon_factory,
) -> PreFixEvidence:
    """Validate, migrate, and fully harvest a task-scoped pre-fix replay database."""
    target, harvested_count = _provision_task_evidence(
        task_id=task.task_id,
        worktree=worktree,
        config=config,
        assert_fresh=assert_fresh,
        migrate=migrate,
        daemon_factory=daemon_factory,
    )
    return PreFixEvidence(
        task_id=task.task_id,
        pre_fix_revision=task.pre_fix_revision,
        target=target,
        worktree=worktree,
        harvested_count=harvested_count,
    )


def provision_forward_task_evidence(
    task: ForwardTask,
    *,
    baseline: ForwardBaseline,
    config: ReplayRuntimeConfig,
    assert_fresh: FreshnessChecker = _assert_database_is_fresh,
    migrate: MigrationRunner = _migrate,
    daemon_factory: DaemonFactory = _daemon_factory,
    resolve_worktree_revision: WorktreeRevisionResolver = _resolve_worktree_revision,
) -> ForwardTaskEvidence:
    """Validate, migrate, and harvest a new task's isolated base revision."""
    if not baseline.matches(task):
        raise ValueError("forward task evidence requires a validated forward baseline for its task")
    if resolve_worktree_revision(baseline.worktree) != task.base_revision:
        raise ValueError("forward baseline checked-out revision does not match the forward task")
    if config.repository_scope() is None:
        raise ValueError("forward task evidence requires an explicit repository_id")
    target, harvested_count = _provision_task_evidence(
        task_id=task.task_id,
        worktree=baseline.worktree,
        config=config,
        assert_fresh=assert_fresh,
        migrate=migrate,
        daemon_factory=daemon_factory,
    )
    return ForwardTaskEvidence(
        task_id=task.task_id,
        base_revision=task.base_revision,
        target=target,
        worktree=baseline.worktree,
        harvested_count=harvested_count,
    )


def _provision_task_evidence(
    *,
    task_id: str,
    worktree: Path,
    config: ReplayRuntimeConfig,
    assert_fresh: FreshnessChecker,
    migrate: MigrationRunner,
    daemon_factory: DaemonFactory,
) -> tuple[ReplayDatabaseTarget, int]:
    """Provision one empty task-scoped target through the canonical harvester."""
    target = replay_database_target(config.database_url, task_id=task_id)
    assert_fresh(target.url)
    migrate(target.url)
    daemon = daemon_factory(
        database_url=target.url,
        repo_path=str(worktree),
        ollama_base_url=config.ollama_base_url,
        ollama_model=config.ollama_model,
        poll_interval=config.poll_interval_seconds,
        embedding_environment=config.embedding_environment,
        repository_id=config.repository_id,
        tenant_id=config.tenant_id,
    )
    return target, daemon.run_once(limit=config.backfill_limit)
