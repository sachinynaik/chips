from __future__ import annotations

from dataclasses import dataclass
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import uuid
from typing import Any

import psycopg
from psycopg import sql

_CONNECT_TIMEOUT_SECONDS = 5
_CONTAINER_STARTUP_TIMEOUT_SECONDS = 20


class DatabaseNotDisposableError(RuntimeError):
    """The test suite would clear committed data in a database it does not own."""


def assert_database_may_be_cleared(mode: str, *, environ: Any) -> None:
    """Allow clearing committed cortex_* data only in a disposable database (H4).

    Root-mode temp databases and test containers are created by the harness.
    An explicit ``CHIPS_TEST_DB_URL`` may point anywhere, including a harvested
    database, so it must be declared disposable with exactly
    ``CHIPS_TEST_DB_DISPOSABLE=1``.
    """
    if mode in {"root", "container"}:
        return
    if environ.get("CHIPS_TEST_DB_DISPOSABLE") == "1":
        return
    raise DatabaseNotDisposableError(
        "refusing to clear cortex_* tables in the database named by CHIPS_TEST_DB_URL: "
        "DB tests commit and then clear all application data. Point it at a throwaway "
        "database and set CHIPS_TEST_DB_DISPOSABLE=1, or unset it to use a temporary "
        "database or a test container."
    )


@dataclass(frozen=True)
class TestDatabasePlan:
    mode: str
    url: str | None = None
    root_url: str | None = None


@dataclass
class TestPostgresContainer:
    """Owned disposable Docker container used only by the test harness."""

    _client: Any
    _container: Any
    _connection_url: str

    def get_connection_url(self) -> str:
        return self._connection_url

    def stop(self) -> None:
        try:
            self._container.remove(force=True)
        finally:
            close = getattr(self._client, "close", None)
            if callable(close):
                close()


def container_fallback_enabled(value: str | None) -> bool:
    """Require an explicit opt-in before local tests create Docker resources."""

    return value == "1"


def build_test_database_plan(
    *,
    explicit_url: str | None,
    root_url: str | None,
) -> TestDatabasePlan:
    if explicit_url:
        return TestDatabasePlan(mode="explicit", url=explicit_url)
    if root_url:
        return TestDatabasePlan(mode="root", root_url=root_url)
    return TestDatabasePlan(mode="container")


def resolve_test_database_plan(
    *,
    explicit_url: str | None,
    root_url: str | None,
) -> TestDatabasePlan:
    plan = build_test_database_plan(explicit_url=explicit_url, root_url=root_url)
    if plan.mode == "explicit":
        return plan
    if plan.mode == "root" and plan.root_url is not None:
        if can_connect_root(plan.root_url):
            return plan
        return TestDatabasePlan(mode="container")
    return plan


def resolve_runtime_database_urls(
    *,
    explicit_url: str | None,
    temp_db: dict[str, str] | None,
    container: Any | None,
) -> tuple[str, str] | None:
    if explicit_url:
        psycopg_url = ensure_connect_timeout_query(explicit_url)
        alembic_url = ensure_connect_timeout_query(
            explicit_url.replace("postgresql://", "postgresql+psycopg://", 1)
        )
        return psycopg_url, alembic_url
    if temp_db:
        url = ensure_connect_timeout_query(temp_db["url"])
        return url, ensure_connect_timeout_query(
            temp_db["url"].replace("postgresql://", "postgresql+psycopg://", 1)
        )
    if container is not None:
        psycopg_url = ensure_connect_timeout_query(
            container.get_connection_url().replace("postgresql+psycopg2://", "postgresql://")
        )
        alembic_url = ensure_connect_timeout_query(
            container.get_connection_url().replace("postgresql+psycopg2", "postgresql+psycopg")
        )
        return psycopg_url, alembic_url
    return None


def create_temporary_database(root_url: str, prefix: str = "chips_test_") -> tuple[str, str]:
    db_name = prefix + uuid.uuid4().hex[:8]
    with _connect_root(root_url) as conn:
        with conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))
    return db_name, replace_database_name(root_url, db_name)


def drop_temporary_database(root_url: str, db_name: str) -> None:
    with _connect_root(root_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                (db_name,),
            )
            cur.execute(
                sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(db_name))
            )


def cleanup_temporary_databases(root_url: str, prefix: str = "chips_test_") -> list[str]:
    dropped: list[str] = []
    with _connect_root(root_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT datname FROM pg_database WHERE datname LIKE %s ORDER BY datname",
                (f"{prefix}%",),
            )
            for (db_name,) in cur.fetchall():
                if not db_name.startswith(prefix):
                    continue
                cur.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                    (db_name,),
                )
                cur.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(db_name))
                )
                dropped.append(db_name)
    return dropped


def can_connect_root(root_url: str) -> bool:
    return can_connect_url(root_url)


def can_connect_url(url: str) -> bool:
    try:
        with psycopg.connect(
            url,
            autocommit=True,
            connect_timeout=_CONNECT_TIMEOUT_SECONDS,
        ):
            return True
    except psycopg.OperationalError:
        return False


def can_start_container_backend(
    image: str,
    *,
    timeout_seconds: int = _CONNECT_TIMEOUT_SECONDS,
) -> bool:
    """Return whether Docker can use an already-local test image promptly."""

    try:
        import docker
        from docker.errors import DockerException
    except ImportError:
        return False

    client = None
    try:
        client = docker.from_env(timeout=timeout_seconds)
        client.ping()
        client.images.get(image)
    except DockerException:
        return False
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            close()
    return True


def start_test_postgres_container(
    image: str,
    *,
    timeout_seconds: int = _CONNECT_TIMEOUT_SECONDS,
) -> Any:
    """Start a disposable Postgres container with an end-to-end deadline."""

    import docker

    client = None
    container = None
    try:
        client = docker.from_env(timeout=timeout_seconds)
        container = client.containers.run(
            image,
            detach=True,
            environment={
                "POSTGRES_USER": "test",
                "POSTGRES_PASSWORD": "test",
                "POSTGRES_DB": "test",
            },
            ports={"5432/tcp": None},
        )
        deadline = time.monotonic() + _CONTAINER_STARTUP_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            container.reload()
            bindings = container.attrs["NetworkSettings"]["Ports"].get("5432/tcp")
            if bindings:
                port = bindings[0]["HostPort"]
                url = f"postgresql://test:test@127.0.0.1:{port}/test"
                try:
                    connection = psycopg.connect(url, connect_timeout=timeout_seconds)
                except psycopg.OperationalError:
                    time.sleep(0.2)
                    continue
                connection.close()
                return TestPostgresContainer(
                    _client=client,
                    _container=container,
                    _connection_url=(
                        "postgresql+psycopg2://test:test@127.0.0.1:"
                        f"{port}/test"
                    ),
                )
            time.sleep(0.2)
        raise TimeoutError("test Postgres container did not become ready before deadline")
    except Exception as error:
        if container is not None:
            try:
                container.remove(force=True)
            except Exception:
                pass
        close = getattr(client, "close", None)
        if callable(close):
            close()
        raise RuntimeError("test Postgres container failed to start") from error


def _connect_root(root_url: str) -> psycopg.Connection:
    try:
        return psycopg.connect(
            root_url,
            autocommit=True,
            connect_timeout=_CONNECT_TIMEOUT_SECONDS,
        )
    except psycopg.OperationalError as exc:
        raise RuntimeError(
            "Unable to connect to test database root URL for temporary database lifecycle management"
        ) from exc


def replace_database_name(url: str, database_name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, f"/{database_name}", parts.query, parts.fragment))


def ensure_connect_timeout_query(url: str, seconds: int = _CONNECT_TIMEOUT_SECONDS) -> str:
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    if not query.get("connect_timeout", "").strip():
        query["connect_timeout"] = str(seconds)
    return urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            parts.path,
            urlencode(query),
            parts.fragment,
        )
    )


def build_test_alembic_config(
    database_url: str,
    *,
    ini_path: str = "alembic.ini",
    connect_timeout_seconds: int = _CONNECT_TIMEOUT_SECONDS,
) -> Any:
    """Build a test-only Alembic config with a bounded database connect.

    Probe success cannot guarantee that the subsequent migration connection
    remains available, so migrations must carry the same timeout guarantee.
    """

    from alembic.config import Config

    cfg = Config(ini_path)
    configured_url = ensure_connect_timeout_query(database_url, connect_timeout_seconds)
    cfg.set_main_option("sqlalchemy.url", configured_url)
    # ConfigParser state can be rewritten by Alembic's environment bootstrap.
    # Keep the test-only URL outside that parser for deterministic migrations.
    cfg.attributes["chips_test_database_url"] = configured_url
    return cfg
