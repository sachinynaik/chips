"""
Test database strategy:
  Dev (fast):  set CHIPS_TEST_DB_URL=postgresql://... AND CHIPS_TEST_DB_DISPOSABLE=1
               to reuse a throwaway DB. Every DB test clears all cortex_* tables
               before and after it runs, so never point this at a real database.
  Isolated:    leave it unset — a root-mode temp DB or a test container is used.

Repository methods commit, so each test's connection rolls back AND clears
committed cortex_* data, which is why the database must be disposable.
"""
import os
from pathlib import Path
import pytest
try:
    import psycopg
except ImportError:
    psycopg = None
from chips.testing.db_harness import (
    assert_database_may_be_cleared,
    build_test_alembic_config,
    can_start_container_backend,
    can_connect_url,
    container_fallback_enabled,
    resolve_runtime_database_urls,
    resolve_test_database_plan,
    create_temporary_database,
    drop_temporary_database,
    start_test_postgres_container,
)

POSTGRES_IMAGE = "pgvector/pgvector:pg16"
_TEST_DB_URL = os.getenv("CHIPS_TEST_DB_URL")
_TEST_DB_ROOT_URL = os.getenv("CHIPS_TEST_DB_ROOT_URL")
# CHIPS_TEST_TMP_ROOT lets the WSL harness keep tmp repos on a container-local,
# root-owned path, so git never needs a safe.directory exception.
_LOCAL_TMP_ROOT = Path(
    os.getenv("CHIPS_TEST_TMP_ROOT") or Path(__file__).parent.parent / ".pytest_tmp"
)


def _clear_cortex_test_data(connection) -> None:
    """Clear committed application data between tests on an explicit shared DB.

    Repository methods commit as part of their production contract, so a final
    connection rollback alone cannot isolate database tests. The migration state
    stays intact; only CHIPS application tables are truncated.
    """
    rows = connection.execute(
        """
        SELECT quote_ident(table_schema) || '.' || quote_ident(table_name)
        FROM information_schema.tables
        WHERE table_schema = 'public'
          AND table_name LIKE 'cortex\\_%' ESCAPE '\\'
        ORDER BY table_name
        """
    ).fetchall()
    tables = [str(row[0]) for row in rows]
    if not tables:
        return
    connection.execute(
        f"TRUNCATE TABLE {', '.join(tables)} RESTART IDENTITY CASCADE"
    )
    connection.commit()


# ---------------------------------------------------------------------------
# Container / URL fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def _resolved_db_plan():
    return resolve_test_database_plan(explicit_url=_TEST_DB_URL, root_url=_TEST_DB_ROOT_URL)


@pytest.fixture(scope="session")
def _container(_resolved_db_plan):
    """Container fallback when no explicit DB is configured and root DB is unavailable."""
    plan = _resolved_db_plan
    if plan.mode != "container":
        yield None
        return
    if not container_fallback_enabled(os.getenv("CHIPS_TEST_ENABLE_CONTAINERS")):
        yield None
        return
    if not can_start_container_backend(POSTGRES_IMAGE):
        yield None
        return
    container = start_test_postgres_container(POSTGRES_IMAGE)
    if container is None:
        raise RuntimeError("test container backend disappeared after readiness preflight")
    try:
        yield container
    finally:
        container.stop()


@pytest.fixture(scope="session")
def _temp_db(_resolved_db_plan):
    plan = _resolved_db_plan
    if plan.mode != "root":
        yield None
        return
    assert plan.root_url is not None
    db_name, db_url = create_temporary_database(plan.root_url)
    try:
        yield {"name": db_name, "url": db_url, "root_url": plan.root_url}
    finally:
        drop_temporary_database(plan.root_url, db_name)


@pytest.fixture(scope="session")
def psycopg_url(_container, _temp_db) -> str:
    """Plain postgresql:// URL for psycopg3 direct connections."""
    urls = resolve_runtime_database_urls(
        explicit_url=_TEST_DB_URL,
        temp_db=_temp_db,
        container=_container,
    )
    if urls is None:
        pytest.skip(
            "No DB-backed test backend available: root Postgres unreachable and container backend unavailable"
        )
    if not can_connect_url(urls[0]):
        pytest.skip("Resolved DB-backed test backend is unreachable")
    return urls[0]


@pytest.fixture(scope="session")
def _chips_alembic_url(_container, _temp_db) -> str:
    """postgresql+psycopg:// URL for SQLAlchemy / Alembic."""
    urls = resolve_runtime_database_urls(
        explicit_url=_TEST_DB_URL,
        temp_db=_temp_db,
        container=_container,
    )
    if urls is None:
        pytest.skip(
            "No DB-backed test backend available: root Postgres unreachable and container backend unavailable"
        )
    if not can_connect_url(urls[0]):
        pytest.skip("Resolved DB-backed test backend is unreachable")
    return urls[1]


# ---------------------------------------------------------------------------
# Migration — runs once per session
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def _root_apply_migrations(_chips_alembic_url):
    from alembic import command

    alembic_url = _chips_alembic_url
    if not alembic_url.startswith(("postgresql://", "postgresql+")):
        raise RuntimeError("resolved test Alembic URL is not a PostgreSQL URL")
    previous_test_url = os.environ.get("CHIPS_TEST_ALEMBIC_DB_URL")
    previous_operational_url = os.environ.get("CHIPS_DB_URL")
    os.environ["CHIPS_TEST_ALEMBIC_DB_URL"] = alembic_url
    # Alembic's environment bootstrap may not retain Config.attributes. Bind the
    # explicit disposable URL for both supported resolver paths during migration.
    os.environ["CHIPS_DB_URL"] = alembic_url
    try:
        cfg = build_test_alembic_config(alembic_url)
        command.upgrade(cfg, "head")
    finally:
        if previous_test_url is None:
            os.environ.pop("CHIPS_TEST_ALEMBIC_DB_URL", None)
        else:
            os.environ["CHIPS_TEST_ALEMBIC_DB_URL"] = previous_test_url
        if previous_operational_url is None:
            os.environ.pop("CHIPS_DB_URL", None)
        else:
            os.environ["CHIPS_DB_URL"] = previous_operational_url


# ---------------------------------------------------------------------------
# Per-test connection with automatic rollback
# ---------------------------------------------------------------------------

@pytest.fixture()
def conn(psycopg_url, _root_apply_migrations, _resolved_db_plan):
    """Isolated connection — writes are rolled back and committed data cleared."""
    if psycopg is None:
        pytest.skip("psycopg not available")
    # H4: never clear a database the harness does not own.
    assert_database_may_be_cleared(_resolved_db_plan.mode, environ=os.environ)
    connection = psycopg.connect(psycopg_url, autocommit=False)
    try:
        _clear_cortex_test_data(connection)
        yield connection
    finally:
        connection.rollback()
        _clear_cortex_test_data(connection)
        connection.close()


@pytest.fixture()
def tmp_path(request):
    """Project-local tmp_path override for Windows-safe test execution."""
    name = request.node.name
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)[:80]
    p = _LOCAL_TMP_ROOT / safe
    p.mkdir(parents=True, exist_ok=True)
    yield p
