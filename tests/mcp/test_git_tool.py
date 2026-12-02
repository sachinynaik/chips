"""RED: MCP /git/recent tool tests."""
from chips.harvester.git_reader import CommitRecord
from chips.harvester.ingestion import GitIngestion
from chips.mcp.tools.git import get_recent_commits


def _commit(sha: str, files: list[str], msg: str = "msg") -> CommitRecord:
    return CommitRecord(
        sha=sha,
        author="dev",
        committed_at="2026-05-10T12:00:00+00:00",
        message=msg,
        files_changed=files,
    )


def test_get_recent_commits_returns_list(conn):
    ingestion = GitIngestion(conn)
    ingestion.ingest_commits([_commit("r001", ["src/a.py"])])

    results = get_recent_commits(conn=conn, limit=10)
    assert isinstance(results, list)
    assert len(results) >= 1


def test_get_recent_commits_includes_sha_and_files(conn):
    ingestion = GitIngestion(conn)
    ingestion.ingest_commits([_commit("r002", ["src/auth.py", "src/test_auth.py"])])

    results = get_recent_commits(conn=conn, limit=10)
    shas = [r["sha"] for r in results]
    assert "r002" in shas

    commit = next(r for r in results if r["sha"] == "r002")
    assert "src/auth.py" in commit["files_changed"]


def test_get_recent_commits_includes_cochange(conn):
    ingestion = GitIngestion(conn)
    ingestion.ingest_commits([_commit("r003", ["src/x.py", "src/y.py"])])

    results = get_recent_commits(conn=conn, limit=10)
    commit = next(r for r in results if r["sha"] == "r003")
    assert "cochange_pairs" in commit


def test_get_recent_commits_limit_respected(conn):
    ingestion = GitIngestion(conn)
    for i in range(10):
        ingestion.ingest_commits([_commit(f"lim{i:03d}", ["src/f.py"])])

    results = get_recent_commits(conn=conn, limit=3)
    assert len(results) <= 3


def test_get_recent_commits_returns_only_the_callers_tenant(conn):
    # V6: commits and co-change pairs carry tenant_id; a tenant sees only its own.
    from chips.harvester.repository_scope import RepositoryScope
    from chips.harvester.storage import PostgresHarvesterStore

    tenant_a = "6a1e3c2b-8d4f-4e5a-9b7c-0d1e2f3a4b5c"
    tenant_b = "7b2f4d3c-9e5a-4f6b-8c7d-1e2f3a4b5c6d"
    for tenant, repo, sha in (
        (tenant_a, "1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f", "tenant-a-commit"),
        (tenant_b, "2d3e4f5a-6b7c-4d8e-9f0a-1b2c3d4e5f6a", "tenant-b-commit"),
    ):
        scope = RepositoryScope.from_values(repository_id=repo, tenant_id=tenant)
        # Same paths in both tenants: the global pair row mixes their counts.
        files = ["src/a.py", "src/b.py"]
        GitIngestion(PostgresHarvesterStore(conn, repository_scope=scope)).ingest_commits(
            [_commit(sha, files)]
        )

    results = get_recent_commits(conn=conn, limit=10, tenant_id=tenant_a)

    assert [r["sha"] for r in results] == ["tenant-a-commit"]
    # Pairs are a global derived table (L1): the (a, b) row now counts both
    # tenants' commits, so a tenant caller gets none rather than another
    # tenant's co-change frequencies.
    assert results[0]["cochange_pairs"] == []
    untenanted = get_recent_commits(conn=conn, limit=10)
    assert {(p["file_a"], p["file_b"], p["frequency"]) for r in untenanted for p in r["cochange_pairs"]} == {
        ("src/a.py", "src/b.py", 2)
    }
