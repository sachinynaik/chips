from __future__ import annotations

from unittest.mock import MagicMock

from chips.evaluation import environment
from chips.evaluation.environment import ReplayDatabaseTarget, ensure_replay_database


def _target() -> ReplayDatabaseTarget:
    return ReplayDatabaseTarget(
        url="postgresql://user:secret@example.test:5432/chips_replay_task_1",
        database_name="chips_replay_task_1",
        task_id="task:1",
    )


def test_ensure_replay_database_creates_only_a_missing_target(monkeypatch) -> None:
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.execute.return_value.fetchone.return_value = None
    connect = MagicMock(return_value=connection)
    monkeypatch.setattr(environment.psycopg, "connect", connect)

    ensure_replay_database(_target())

    assert connect.call_args.args == ("postgresql://user:secret@example.test:5432/postgres",)
    assert connect.call_args.kwargs == {"autocommit": True}
    assert connection.execute.call_count == 2
    assert "CREATE DATABASE" in str(connection.execute.call_args_list[1].args[0])


def test_ensure_replay_database_does_not_create_an_existing_target(monkeypatch) -> None:
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.execute.return_value.fetchone.return_value = (True,)
    monkeypatch.setattr(environment.psycopg, "connect", MagicMock(return_value=connection))

    ensure_replay_database(_target())

    assert connection.execute.call_count == 1
