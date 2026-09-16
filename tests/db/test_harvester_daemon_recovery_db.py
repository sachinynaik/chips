from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from chips.harvester.daemon import HarvesterDaemon
from chips.harvester.git_reader import CommitRecord
from chips.harvester.status_repository import HarvesterStatusRepository


def _commit() -> CommitRecord:
    return CommitRecord(
        sha="daemon-recovery-commit",
        author="runtime-proof",
        committed_at="2026-09-12T00:00:00+00:00",
        message="fix harvester recovery boundary",
        files_changed=["src/chips/harvester/daemon.py"],
    )


def _embedder(*, failure: Exception | None = None) -> MagicMock:
    provider = MagicMock()
    if failure is None:
        provider.embed_batch.side_effect = lambda texts: [[0.1] * 768 for _ in texts]
    else:
        provider.embed_batch.side_effect = failure
    return provider


def test_daemon_provider_failure_rolls_back_data_and_a_retry_converges(conn) -> None:
    """A provider interruption leaves durable lifecycle evidence, not partial truth."""
    commit = _commit()
    failed_daemon = HarvesterDaemon(
        conn,
        _embedder(failure=OSError("embedding provider unavailable")),
        repo_path=".",
    )

    with patch("chips.harvester.daemon.GitReader") as reader_class:
        reader_class.return_value.commits_since.return_value = [commit]
        with pytest.raises(OSError, match="embedding provider unavailable"):
            failed_daemon.run_once()

    assert conn.execute(
        "SELECT count(*) FROM cortex_git_commits WHERE sha = %s", (commit.sha,)
    ).fetchone()[0] == 0
    assert conn.execute(
        "SELECT count(*) FROM cortex_memories WHERE source = %s", (commit.sha,)
    ).fetchone()[0] == 0

    failed_status = HarvesterStatusRepository(conn).get()
    assert failed_status is not None
    assert failed_status.last_run_result == "failed"
    assert failed_status.active_run_id is None
    assert failed_status.consecutive_failures == 1
    assert failed_status.last_error == "embedding provider unavailable"

    retry_daemon = HarvesterDaemon(conn, _embedder(), repo_path=".")
    with patch("chips.harvester.daemon.GitReader") as reader_class:
        reader_class.return_value.commits_since.return_value = [commit]
        assert retry_daemon.run_once() == 1

    assert conn.execute(
        "SELECT count(*) FROM cortex_git_commits WHERE sha = %s", (commit.sha,)
    ).fetchone()[0] == 1
    assert conn.execute(
        "SELECT count(*) FROM cortex_memories WHERE source = %s", (commit.sha,)
    ).fetchone()[0] == 1

    recovered_status = HarvesterStatusRepository(conn).get()
    assert recovered_status is not None
    assert recovered_status.last_run_result == "succeeded"
    assert recovered_status.active_run_id is None
    assert recovered_status.consecutive_failures == 0
    assert recovered_status.last_error is None
