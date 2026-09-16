"""Deploy entrypoint for one HarvesterDaemon instance against one repo.

One container per repo_path (HarvesterDaemon has no multi-repo loop). Runs a
one-time large-limit backfill before the normal 60s-poll loop, so the daemon
doesn't silently cap at the newest 100 commits on first start (see
fix(harvester): thread limit through HarvesterDaemon.run_once).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping

import psycopg

from chips.harvester.daemon import HarvesterDaemon
from chips.harvester.embedding import create_embedding_provider
from chips.harvester.repository_scope import RepositoryScope
from chips.harvester.recovery import ReplayRequest
from chips.harvester.recovery_controller import HarvesterRecoveryController
from chips.harvester.replay_checkpoint_repository import ReplayCheckpointRepository
from chips.harvester.status_repository import HarvesterStatusRepository

logger = logging.getLogger(__name__)


def build_daemon(
    database_url: str,
    repo_path: str,
    ollama_base_url: str = "http://localhost:11434",
    ollama_model: str = "nomic-embed-text",
    poll_interval: int = 60,
    repository_id: str | None = None,
    tenant_id: str | None = None,
    embedding_environment: Mapping[str, str] | None = None,
) -> HarvesterDaemon:
    daemon, _ = _build_daemon_and_status_repository(
        database_url=database_url,
        repo_path=repo_path,
        ollama_base_url=ollama_base_url,
        ollama_model=ollama_model,
        poll_interval=poll_interval,
        repository_scope=_repository_scope_from_values(repository_id, tenant_id),
        embedding_environment=embedding_environment,
    )
    return daemon


def build_recovery_controller(
    database_url: str,
    repo_path: str,
    ollama_base_url: str = "http://localhost:11434",
    ollama_model: str = "nomic-embed-text",
    poll_interval: int = 60,
    repository_id: str | None = None,
    tenant_id: str | None = None,
    embedding_environment: Mapping[str, str] | None = None,
) -> HarvesterRecoveryController:
    """Build an explicit operator-only recovery controller for one repository."""

    daemon, status_repository = _build_daemon_and_status_repository(
        database_url=database_url,
        repo_path=repo_path,
        ollama_base_url=ollama_base_url,
        ollama_model=ollama_model,
        poll_interval=poll_interval,
        repository_scope=_repository_scope_from_values(repository_id, tenant_id),
        embedding_environment=embedding_environment,
    )
    checkpoint_conn = psycopg.connect(database_url)
    return HarvesterRecoveryController(
        status_repository=status_repository,
        checkpoint_repository=ReplayCheckpointRepository(checkpoint_conn),
        daemon=daemon,
    )


def _build_daemon_and_status_repository(
    *,
    database_url: str,
    repo_path: str,
    ollama_base_url: str,
    ollama_model: str,
    poll_interval: int,
    repository_scope: RepositoryScope | None,
    embedding_environment: Mapping[str, str] | None,
) -> tuple[HarvesterDaemon, HarvesterStatusRepository]:
    provider_environment = dict(os.environ if embedding_environment is None else embedding_environment)
    provider_name = provider_environment.get("CHIPS_EMBEDDING_PROVIDER", "ollama")
    if provider_name.strip().lower() == "ollama":
        provider_environment.setdefault("OLLAMA_BASE_URL", ollama_base_url)
        provider_environment.setdefault("OLLAMA_MODEL", ollama_model)
    embedder = create_embedding_provider(environment=provider_environment)

    conn = psycopg.connect(database_url)
    heartbeat_conn = psycopg.connect(database_url)
    status_repository = HarvesterStatusRepository(heartbeat_conn)
    daemon = HarvesterDaemon(
        conn,
        embedder,
        repo_path,
        poll_interval=poll_interval,
        heartbeat_status_repository=status_repository,
        repository_scope=repository_scope,
    )
    return daemon, status_repository


def _repository_scope_from_values(
    repository_id: str | None, tenant_id: str | None
) -> RepositoryScope | None:
    if repository_id is None:
        if tenant_id is not None:
            raise ValueError("tenant_id requires an explicit repository_id")
        return None
    return RepositoryScope.from_values(repository_id=repository_id, tenant_id=tenant_id)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    recovery_request = _recovery_request_from_environment()
    database_url = os.environ["DATABASE_URL"]
    repo_path = os.environ["REPO_PATH"]
    ollama_base_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    ollama_model = os.environ.get("OLLAMA_MODEL", "nomic-embed-text")
    poll_interval = int(os.environ.get("POLL_INTERVAL", "60"))
    repository_id = os.environ.get("CHIPS_REPOSITORY_ID")
    tenant_id = os.environ.get("CHIPS_TENANT_ID")
    if recovery_request is not None:
        result = build_recovery_controller(
            database_url=database_url,
            repo_path=repo_path,
            ollama_base_url=ollama_base_url,
            ollama_model=ollama_model,
            poll_interval=poll_interval,
            repository_id=repository_id,
            tenant_id=tenant_id,
        ).resume_blocked(recovery_request)
        logger.info("Operator replay completed: %d commits", result.replayed_count)
        return
    daemon = build_daemon(
        database_url=database_url,
        repo_path=repo_path,
        ollama_base_url=ollama_base_url,
        ollama_model=ollama_model,
        poll_interval=poll_interval,
        repository_id=repository_id,
        tenant_id=tenant_id,
    )
    backfill_limit = int(os.environ.get("BACKFILL_LIMIT", "100000"))
    backfilled = daemon.run_once(limit=backfill_limit)
    logger.info("Initial backfill: %d memories", backfilled)
    daemon.run()


def _recovery_request_from_environment() -> ReplayRequest | None:
    start_exclusive_sha = os.environ.get("RECOVERY_START_EXCLUSIVE_SHA")
    end_inclusive_sha = os.environ.get("RECOVERY_END_INCLUSIVE_SHA")
    limit_text = os.environ.get("RECOVERY_LIMIT")
    if not any((start_exclusive_sha, end_inclusive_sha, limit_text)):
        return None
    if (
        start_exclusive_sha is None
        or end_inclusive_sha is None
        or limit_text is None
    ):
        raise RuntimeError(
            "all recovery range variables must be supplied for an operator replay"
        )
    try:
        limit = int(limit_text)
    except ValueError as exc:
        raise RuntimeError("RECOVERY_LIMIT must be an integer") from exc
    return ReplayRequest(
        start_exclusive_sha=start_exclusive_sha,
        end_inclusive_sha=end_inclusive_sha,
        limit=limit,
    )


if __name__ == "__main__":
    main()
