from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import pytest

from chips.ops.harvest import build_daemon


def test_build_daemon_wires_repo_path_and_poll_interval():
    with patch("chips.ops.harvest.psycopg.connect") as mock_connect:
        data_conn = MagicMock()
        status_conn = MagicMock()
        mock_connect.side_effect = [data_conn, status_conn]
        daemon = build_daemon(
            database_url="postgresql://postgres:postgres@127.0.0.1:5498/postgres",
            repo_path="/repos/chips",
            ollama_base_url="http://127.0.0.1:11434",
            ollama_model="nomic-embed-text",
            poll_interval=45,
        )
    database_url = "postgresql://postgres:postgres@127.0.0.1:5498/postgres"
    assert mock_connect.call_args_list == [call(database_url), call(database_url)]
    assert daemon._repo_path == "/repos/chips"
    assert daemon._poll_interval == 45
    assert daemon._heartbeat_status_repository is not None
    assert daemon._heartbeat_status_repository._conn is status_conn


def test_build_daemon_wires_explicit_repository_scope() -> None:
    with patch("chips.ops.harvest.psycopg.connect") as mock_connect:
        mock_connect.side_effect = [MagicMock(), MagicMock()]
        daemon = build_daemon(
            database_url="postgresql://postgres:postgres@127.0.0.1:5498/postgres",
            repo_path="/repos/chips",
            ollama_base_url="http://127.0.0.1:11434",
            ollama_model="nomic-embed-text",
            repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
            tenant_id="3a5d5de5-bf50-4527-8940-3de32a19cf49",
        )

    assert str(daemon._harvester_store._repository_scope.repository_id) == (
        "81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa"
    )
    assert daemon._harvester_store._repository_scope.tenant_id == (
        "3a5d5de5-bf50-4527-8940-3de32a19cf49"
    )


def test_build_daemon_wires_embedder_base_url_and_model():
    with patch("chips.ops.harvest.psycopg.connect") as mock_connect:
        mock_connect.side_effect = [MagicMock(), MagicMock()]
        daemon = build_daemon(
            database_url="postgresql://postgres:postgres@127.0.0.1:5498/postgres",
            repo_path="/repos/chips",
            ollama_base_url="http://127.0.0.1:11434",
            ollama_model="nomic-embed-text",
        )
    assert daemon._embedder._base_url == "http://127.0.0.1:11434"
    assert daemon._embedder._model == "nomic-embed-text"


def test_build_recovery_controller_uses_a_separate_checkpoint_connection():
    from chips.ops.harvest import build_recovery_controller

    with patch("chips.ops.harvest.psycopg.connect") as mock_connect:
        data_conn = MagicMock()
        status_conn = MagicMock()
        checkpoint_conn = MagicMock()
        mock_connect.side_effect = [data_conn, status_conn, checkpoint_conn]

        controller = build_recovery_controller(
            database_url="postgresql://postgres:postgres@127.0.0.1:5498/postgres",
            repo_path="/repos/chips",
            ollama_base_url="http://127.0.0.1:11434",
            ollama_model="nomic-embed-text",
            poll_interval=45,
        )

    assert mock_connect.call_count == 3
    assert controller._status_repository._conn is status_conn
    assert controller._checkpoint_repository._conn is checkpoint_conn
    assert controller._daemon._conn is data_conn


def test_main_rejects_a_partial_operator_replay_range(monkeypatch):
    from chips.ops.harvest import main

    monkeypatch.setenv("RECOVERY_START_EXCLUSIVE_SHA", "base-sha")
    monkeypatch.delenv("RECOVERY_END_INCLUSIVE_SHA", raising=False)
    monkeypatch.delenv("RECOVERY_LIMIT", raising=False)

    with pytest.raises(RuntimeError, match="all recovery range variables"):
        main()


def test_main_runs_only_the_explicit_operator_resume_path(monkeypatch):
    from chips.harvester.recovery import ReplayRequest
    from chips.ops.harvest import main

    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5498/postgres")
    monkeypatch.setenv("REPO_PATH", "/repos/chips")
    monkeypatch.setenv("RECOVERY_START_EXCLUSIVE_SHA", "base-sha")
    monkeypatch.setenv("RECOVERY_END_INCLUSIVE_SHA", "target-sha")
    monkeypatch.setenv("RECOVERY_LIMIT", "25")
    controller = MagicMock()
    controller.resume_blocked.return_value.replayed_count = 4

    with (
        patch("chips.ops.harvest.build_recovery_controller", return_value=controller),
        patch("chips.ops.harvest.build_daemon") as build_daemon,
    ):
        main()

    controller.resume_blocked.assert_called_once_with(
        ReplayRequest("base-sha", "target-sha", 25)
    )
    build_daemon.assert_not_called()


# ── H2: a run that died mid-lease must not wedge every restart ───────────────

def _status(result, heartbeat_age_s, run_id="11111111-1111-1111-1111-111111111111"):
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    from uuid import UUID

    now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
    beat = None if heartbeat_age_s is None else now - timedelta(seconds=heartbeat_age_s)
    return now, SimpleNamespace(
        last_run_result=result, last_heartbeat_at=beat, active_run_id=UUID(run_id),
        poll_interval_seconds=60,
    )


def test_startup_fences_an_expired_lease_and_stops_with_the_resume_path():
    from chips.ops.harvest import HarvesterLeaseFenced, fence_expired_lease_on_startup

    now, status = _status("running", heartbeat_age_s=3600)
    repo = MagicMock(**{"get.return_value": status, "fence_stale_active_lease.return_value": True})

    with pytest.raises(HarvesterLeaseFenced, match="RECOVERY_START_EXCLUSIVE_SHA"):
        fence_expired_lease_on_startup(repo, now=now)
    kwargs = repo.fence_stale_active_lease.call_args.kwargs
    assert repo.fence_stale_active_lease.call_args.args[1] == status.active_run_id
    assert kwargs["stale_before"] == now - __import__("datetime").timedelta(seconds=300)


@pytest.mark.parametrize("result,age", [("running", 10), ("succeeded", 3600), ("blocked", 3600), (None, None)])
def test_startup_leaves_live_or_finished_leases_alone(result, age):
    from chips.ops.harvest import fence_expired_lease_on_startup

    now, status = _status(result, heartbeat_age_s=age)
    repo = MagicMock(**{"get.return_value": status if result else None})
    fence_expired_lease_on_startup(repo, now=now)
    repo.fence_stale_active_lease.assert_not_called()


def test_startup_reports_a_lease_that_changed_while_fencing():
    from chips.ops.harvest import fence_expired_lease_on_startup

    now, status = _status("replaying", heartbeat_age_s=None)
    repo = MagicMock(**{"get.return_value": status, "fence_stale_active_lease.return_value": False})
    with pytest.raises(RuntimeError, match="changed before the stale lease could be fenced"):
        fence_expired_lease_on_startup(repo, now=now)
