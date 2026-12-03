from __future__ import annotations

from unittest.mock import MagicMock
from unittest.mock import patch

import psycopg
import pytest
from psycopg import sql

from chips.testing.db_harness import (
    build_test_alembic_config,
    build_test_database_plan,
    can_start_container_backend,
    can_connect_url,
    container_fallback_enabled,
    can_connect_root,
    cleanup_temporary_databases,
    create_temporary_database,
    drop_temporary_database,
    ensure_connect_timeout_query,
    replace_database_name,
    resolve_runtime_database_urls,
    resolve_test_database_plan,
    start_test_postgres_container,
)


def test_build_test_database_plan_prefers_explicit_url():
    plan = build_test_database_plan(
        explicit_url="postgresql://u:p@h/db",
        root_url="postgresql://u:p@h/postgres",
    )

    assert plan.mode == "explicit"
    assert plan.url == "postgresql://u:p@h/db"


def test_build_test_database_plan_uses_root_mode_when_only_root_url_is_set():
    plan = build_test_database_plan(
        explicit_url=None,
        root_url="postgresql://u:p@h/postgres",
    )

    assert plan.mode == "root"
    assert plan.root_url == "postgresql://u:p@h/postgres"


def test_build_test_database_plan_falls_back_to_container_mode():
    plan = build_test_database_plan(
        explicit_url=None,
        root_url=None,
    )

    assert plan.mode == "container"


def test_container_fallback_requires_explicit_opt_in():
    assert container_fallback_enabled(None) is False
    assert container_fallback_enabled("0") is False
    assert container_fallback_enabled("1") is True


def test_resolve_test_database_plan_prefers_explicit_without_connect_probe():
    with patch("chips.testing.db_harness.can_connect_root") as probe:
        plan = resolve_test_database_plan(
            explicit_url="postgresql://u:p@h/db",
            root_url="postgresql://u:p@h/postgres",
        )

    assert plan.mode == "explicit"
    probe.assert_not_called()


def test_resolve_test_database_plan_uses_root_when_root_is_reachable():
    with patch("chips.testing.db_harness.can_connect_root", return_value=True) as probe:
        plan = resolve_test_database_plan(
            explicit_url=None,
            root_url="postgresql://u:p@h/postgres",
        )

    assert plan.mode == "root"
    probe.assert_called_once_with("postgresql://u:p@h/postgres")


def test_resolve_test_database_plan_falls_back_to_container_when_root_is_unreachable():
    with patch("chips.testing.db_harness.can_connect_root", return_value=False) as probe:
        plan = resolve_test_database_plan(
            explicit_url=None,
            root_url="postgresql://u:p@h/postgres",
        )

    assert plan.mode == "container"
    probe.assert_called_once_with("postgresql://u:p@h/postgres")


def test_replace_database_name_swaps_path_only():
    assert (
        replace_database_name("postgresql://u:p@localhost:5432/postgres?sslmode=disable", "chips_test_1234")
        == "postgresql://u:p@localhost:5432/chips_test_1234?sslmode=disable"
    )


def test_ensure_connect_timeout_query_adds_timeout_when_missing():
    assert (
        ensure_connect_timeout_query("postgresql+psycopg://u:p@h/test")
        == "postgresql+psycopg://u:p@h/test?connect_timeout=5"
    )


def test_ensure_connect_timeout_query_preserves_existing_query_and_does_not_duplicate():
    assert (
        ensure_connect_timeout_query(
            "postgresql+psycopg://u:p@h/test?sslmode=disable"
        )
        == "postgresql+psycopg://u:p@h/test?sslmode=disable&connect_timeout=5"
    )
    assert (
        ensure_connect_timeout_query(
            "postgresql+psycopg://u:p@h/test?connect_timeout=9"
        )
        == "postgresql+psycopg://u:p@h/test?connect_timeout=9"
    )


def test_ensure_connect_timeout_query_replaces_a_blank_timeout():
    assert (
        ensure_connect_timeout_query("postgresql://db/chips?connect_timeout=")
        == "postgresql://db/chips?connect_timeout=5"
    )


def test_build_test_alembic_config_applies_bounded_connect_timeout():
    cfg = build_test_alembic_config(
        "postgresql+psycopg://user:pass@db.example/chips?sslmode=disable",
        ini_path="alembic.ini",
        connect_timeout_seconds=2,
    )

    configured_url = cfg.get_main_option("sqlalchemy.url")
    assert "sslmode=disable" in configured_url
    assert "connect_timeout=2" in configured_url
    assert cfg.attributes["chips_test_database_url"] == configured_url


def test_create_temporary_database_creates_db_and_returns_derived_url():
    fake_cursor = MagicMock()
    fake_conn = MagicMock()
    fake_conn.cursor.return_value.__enter__.return_value = fake_cursor
    fake_connect = MagicMock()
    fake_connect.return_value.__enter__.return_value = fake_conn

    with patch("chips.testing.db_harness.psycopg.connect", fake_connect):
        with patch("chips.testing.db_harness.uuid.uuid4") as mock_uuid:
            mock_uuid.return_value.hex = "abcdef1234567890"
            db_name, db_url = create_temporary_database("postgresql://u:p@h/postgres")

    assert db_name == "chips_test_abcdef12"
    assert db_url == "postgresql://u:p@h/chips_test_abcdef12"
    assert fake_connect.call_args.kwargs["connect_timeout"] == 5
    query = fake_cursor.execute.call_args.args[0]
    assert isinstance(query, sql.Composed)
    assert "chips_test_abcdef12" in str(query)


def test_drop_temporary_database_issues_drop_sql():
    fake_cursor = MagicMock()
    fake_conn = MagicMock()
    fake_conn.cursor.return_value.__enter__.return_value = fake_cursor
    fake_connect = MagicMock()
    fake_connect.return_value.__enter__.return_value = fake_conn

    with patch("chips.testing.db_harness.psycopg.connect", fake_connect):
        drop_temporary_database("postgresql://u:p@h/postgres", "chips_test_deadbeef")

    assert fake_connect.call_args.kwargs["connect_timeout"] == 5
    assert fake_cursor.execute.call_args_list[0].args == (
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
        ("chips_test_deadbeef",),
    )
    drop_query = fake_cursor.execute.call_args_list[1].args[0]
    assert isinstance(drop_query, sql.Composed)
    assert "chips_test_deadbeef" in str(drop_query)


def test_cleanup_temporary_databases_drops_only_matching_prefix():
    fake_cursor = MagicMock()
    fake_cursor.fetchall.return_value = [("chips_test_one",), ("chips_test_two",), ("other_db",)]
    fake_conn = MagicMock()
    fake_conn.cursor.return_value.__enter__.return_value = fake_cursor
    fake_connect = MagicMock()
    fake_connect.return_value.__enter__.return_value = fake_conn

    with patch("chips.testing.db_harness.psycopg.connect", fake_connect):
        dropped = cleanup_temporary_databases("postgresql://u:p@h/postgres", prefix="chips_test_")

    assert dropped == ["chips_test_one", "chips_test_two"]
    assert fake_connect.call_args.kwargs["connect_timeout"] == 5
    assert fake_cursor.execute.call_args_list[0].args[0].startswith("SELECT datname FROM pg_database")
    assert fake_cursor.execute.call_args_list[1].args == (
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
        ("chips_test_one",),
    )
    first_drop = fake_cursor.execute.call_args_list[2].args[0]
    assert isinstance(first_drop, sql.Composed)
    assert "chips_test_one" in str(first_drop)
    assert fake_cursor.execute.call_args_list[3].args == (
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
        ("chips_test_two",),
    )
    second_drop = fake_cursor.execute.call_args_list[4].args[0]
    assert isinstance(second_drop, sql.Composed)
    assert "chips_test_two" in str(second_drop)


def test_cleanup_temporary_databases_raises_clear_error_on_connection_failure():
    with patch(
        "chips.testing.db_harness.psycopg.connect",
        side_effect=psycopg.OperationalError("connect timed out"),
    ):
        with pytest.raises(RuntimeError, match="Unable to connect to test database root URL"):
            cleanup_temporary_databases("postgresql://u:p@h/postgres", prefix="chips_test_")


def test_can_connect_root_returns_false_on_operational_error():
    with patch(
        "chips.testing.db_harness.psycopg.connect",
        side_effect=psycopg.OperationalError("connect timed out"),
    ):
        assert can_connect_root("postgresql://u:p@h/postgres") is False


def test_can_connect_url_uses_timeout_and_returns_true_on_success():
    fake_connect = MagicMock()
    fake_connect.return_value.__enter__.return_value = MagicMock()

    with patch("chips.testing.db_harness.psycopg.connect", fake_connect):
        assert can_connect_url("postgresql://u:p@h/test") is True

    assert fake_connect.call_args.kwargs["connect_timeout"] == 5


def test_can_connect_url_returns_false_on_operational_error():
    with patch(
        "chips.testing.db_harness.psycopg.connect",
        side_effect=psycopg.OperationalError("connect timed out"),
    ):
        assert can_connect_url("postgresql://u:p@h/test") is False


def test_can_start_container_backend_pings_with_bounded_timeout():
    client = MagicMock()
    with patch("docker.from_env", return_value=client) as from_env:
        assert (
            can_start_container_backend(
                "pgvector/pgvector:pg16", timeout_seconds=2
            )
            is True
        )

    from_env.assert_called_once_with(timeout=2)
    client.ping.assert_called_once_with()
    client.images.get.assert_called_once_with("pgvector/pgvector:pg16")
    client.close.assert_called_once_with()


def test_can_start_container_backend_returns_false_when_docker_is_unavailable():
    from docker.errors import DockerException

    with patch(
        "docker.from_env", side_effect=DockerException("daemon unavailable")
    ):
        assert (
            can_start_container_backend(
                "pgvector/pgvector:pg16", timeout_seconds=2
            )
            is False
        )


def test_can_start_container_backend_returns_false_when_image_is_not_local():
    from docker.errors import ImageNotFound

    client = MagicMock()
    client.images.get.side_effect = ImageNotFound("image missing")
    with patch("docker.from_env", return_value=client):
        assert (
            can_start_container_backend(
                "pgvector/pgvector:pg16", timeout_seconds=2
            )
            is False
        )


def test_start_test_postgres_container_uses_bounded_docker_client_timeout():
    client = MagicMock()
    container = MagicMock()
    container.attrs = {
        "NetworkSettings": {"Ports": {"5432/tcp": [{"HostPort": "4242"}]}}
    }
    connection = MagicMock()
    client.containers.run.return_value = container
    with (
        patch("docker.from_env", return_value=client) as from_env,
        patch("chips.testing.db_harness.psycopg.connect", return_value=connection),
    ):
        result = start_test_postgres_container(
            "pgvector/pgvector:pg16", timeout_seconds=2
        )

    assert result is not None
    assert result.get_connection_url() == "postgresql+psycopg2://test:test@127.0.0.1:4242/test"
    from_env.assert_called_once_with(timeout=2)
    client.containers.run.assert_called_once_with(
        "pgvector/pgvector:pg16",
        detach=True,
        environment={"POSTGRES_USER": "test", "POSTGRES_PASSWORD": "test", "POSTGRES_DB": "test"},
        ports={"5432/tcp": None},
    )
    container.reload.assert_called_once_with()
    connection.close.assert_called_once_with()
    result.stop()
    container.remove.assert_called_once_with(force=True)
    client.close.assert_called_once_with()


def test_start_test_postgres_container_raises_when_start_fails():
    client = MagicMock()
    container = MagicMock()
    container.reload.side_effect = RuntimeError("container failed")
    client.containers.run.return_value = container
    with patch("docker.from_env", return_value=client):
        with pytest.raises(RuntimeError, match="test Postgres container failed to start"):
            start_test_postgres_container("pgvector/pgvector:pg16", timeout_seconds=2)

    container.remove.assert_called_once_with(force=True)
    client.close.assert_called_once_with()


def test_start_test_postgres_container_raises_when_unready_at_deadline():
    client = MagicMock()
    container = MagicMock()
    container.attrs = {
        "NetworkSettings": {"Ports": {"5432/tcp": [{"HostPort": "4242"}]}}
    }
    client.containers.run.return_value = container
    with (
        patch("docker.from_env", return_value=client),
        patch(
            "chips.testing.db_harness.psycopg.connect",
            side_effect=psycopg.OperationalError("not ready"),
        ),
        patch("chips.testing.db_harness.time.monotonic", side_effect=[0.0, 0.0, 21.0]),
        patch("chips.testing.db_harness.time.sleep"),
    ):
        with pytest.raises(RuntimeError, match="test Postgres container failed to start"):
            start_test_postgres_container("pgvector/pgvector:pg16")

    container.remove.assert_called_once_with(force=True)
    client.close.assert_called_once_with()


def test_resolve_runtime_database_urls_prefers_explicit_url():
    urls = resolve_runtime_database_urls(
        explicit_url="postgresql://u:p@h/db",
        temp_db=None,
        container=None,
    )

    assert urls == (
        "postgresql://u:p@h/db?connect_timeout=5",
        "postgresql+psycopg://u:p@h/db?connect_timeout=5",
    )


def test_resolve_runtime_database_urls_uses_temp_db_when_available():
    urls = resolve_runtime_database_urls(
        explicit_url=None,
        temp_db={"url": "postgresql://u:p@h/chips_test_1234"},
        container=None,
    )

    assert urls == (
        "postgresql://u:p@h/chips_test_1234?connect_timeout=5",
        "postgresql+psycopg://u:p@h/chips_test_1234?connect_timeout=5",
    )


def test_resolve_runtime_database_urls_uses_container_url_when_available():
    container = MagicMock()
    container.get_connection_url.return_value = "postgresql+psycopg2://u:p@h/test"

    urls = resolve_runtime_database_urls(
        explicit_url=None,
        temp_db=None,
        container=container,
    )

    assert urls == (
        "postgresql://u:p@h/test?connect_timeout=5",
        "postgresql+psycopg://u:p@h/test?connect_timeout=5",
    )


def test_resolve_runtime_database_urls_returns_none_when_no_backend_is_available():
    urls = resolve_runtime_database_urls(
        explicit_url=None,
        temp_db=None,
        container=None,
    )

    assert urls is None


# ── H4: committed test data may be cleared only on a disposable database ──

@pytest.mark.parametrize("mode", ["root", "container"])
def test_harness_created_databases_may_be_cleared(mode):
    from chips.testing.db_harness import assert_database_may_be_cleared

    assert_database_may_be_cleared(mode, environ={})


def test_explicit_database_is_not_cleared_without_disposable_opt_in():
    from chips.testing.db_harness import DatabaseNotDisposableError, assert_database_may_be_cleared

    with pytest.raises(DatabaseNotDisposableError, match="CHIPS_TEST_DB_DISPOSABLE=1"):
        assert_database_may_be_cleared("explicit", environ={})
    with pytest.raises(DatabaseNotDisposableError):
        assert_database_may_be_cleared("explicit", environ={"CHIPS_TEST_DB_DISPOSABLE": "true"})


def test_explicit_database_may_be_cleared_with_disposable_opt_in():
    from chips.testing.db_harness import assert_database_may_be_cleared

    assert_database_may_be_cleared("explicit", environ={"CHIPS_TEST_DB_DISPOSABLE": "1"})


def test_harness_script_and_ci_declare_their_throwaway_database_disposable():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    assert "CHIPS_TEST_DB_DISPOSABLE=1" in (root / "scripts" / "test-in-wsl-docker.sh").read_text(encoding="utf-8")
    assert "CHIPS_TEST_DB_DISPOSABLE" in (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
