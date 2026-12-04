from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from chips.harvester.daemon import HarvesterDaemon
from chips.harvester.git_reader import CommitRecord, FileSignal
from chips.harvester.ingestion import GitIngestion
from chips.harvester.repository_scope import RepositoryScope
from chips.harvester.storage import (
    DERIVED_TABLES,
    TRUTH_TABLES,
    PostgresHarvesterStore,
    IngestedCommitCursor,
    LegacyUnscopedHistoryError,
    RepositoryScopeCollisionError,
    is_derived_table,
    is_truth_table,
)


def _commit(sha: str, files: list[str]) -> CommitRecord:
    return CommitRecord(
        sha=sha,
        author="test",
        committed_at="2026-06-20T00:00:00+00:00",
        message=f"commit {sha}",
        files_changed=files,
    )


def test_postgres_store_scopes_raw_git_writes_and_provenance_reads() -> None:
    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = [
        ("a" * 40, ["src/chips/compiler/retrieval.py"])
    ]
    scope = RepositoryScope.from_values(
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        tenant_id="3a5d5de5-bf50-4527-8940-3de32a19cf49",
    )
    store = PostgresHarvesterStore(connection, repository_scope=scope)

    store.append_git_commits([_commit("a" * 40, ["src/chips/compiler/retrieval.py"])])
    store.files_for_commit_sources(["a" * 40])

    write_statement, write_params = connection.execute.call_args_list[0].args
    assert "repository_id" in write_statement
    assert "tenant_id" in write_statement
    assert write_params[1:3] == (str(scope.repository_id), scope.tenant_id)

    read_statement, read_params = connection.execute.call_args_list[1].args
    rendered_read_statement = str(read_statement)
    assert "repository_id = %s" in rendered_read_statement
    assert "tenant_id = %s" in rendered_read_statement
    assert read_params == (["a" * 40], str(scope.repository_id), scope.tenant_id)


def test_postgres_store_filters_related_test_cochanges_before_applying_limit() -> None:
    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = []
    store = PostgresHarvesterStore(connection)

    assert store.test_cochanges_for_files(["src/auth.py"], limit=4) == []

    statement, params = connection.execute.call_args.args
    rendered = str(statement)
    assert "file_b LIKE 'tests/%%'" in rendered
    assert "file_a LIKE 'tests/%%'" in rendered
    assert "_test" in rendered
    assert "ORDER BY frequency DESC, file_a ASC, file_b ASC" in rendered
    assert params == (["src/auth.py"], ["src/auth.py"], 4)


@pytest.mark.parametrize(
    "read",
    [
        lambda store: store.cochanges_for_files(["src/auth.py"], limit=4, tenant_id="tenant-1"),
        lambda store: store.test_cochanges_for_files(["src/auth.py"], limit=4, tenant_id="tenant-1"),
        lambda store: store.test_cochanges(scope="auth", limit=4, tenant_id="tenant-1"),
    ],
    ids=["cochanges_for_files", "test_cochanges_for_files", "test_cochanges"],
)
def test_postgres_store_gives_a_tenant_no_cochange_pairs_without_reading_them(read) -> None:
    # cortex_cochange_pairs is a global derived table with no tenant written, so a
    # tenant read could only show other tenants' counts. The rule is explicit, as in
    # mcp.tools.git.get_recent_commits (V6): no rows, and the table is not read.
    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = [("src/auth.py", "tests/test_auth.py", 9, None)]
    store = PostgresHarvesterStore(connection)

    assert read(store) == []
    connection.execute.assert_not_called()


def test_postgres_store_rejects_a_sha_owned_by_another_scope() -> None:
    connection = MagicMock()
    connection.execute.return_value.fetchone.return_value = None
    scope = RepositoryScope.from_values(
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        tenant_id="3a5d5de5-bf50-4527-8940-3de32a19cf49",
    )
    store = PostgresHarvesterStore(connection, repository_scope=scope)

    with pytest.raises(RepositoryScopeCollisionError, match="different repository scope"):
        store.append_git_commits([_commit("a" * 40, ["src/chips/compiler/retrieval.py"])])


def test_postgres_store_names_unscoped_legacy_history_instead_of_another_scope() -> None:
    """H5: a SHA held by a pre-scoping (NULL repository_id) row is not another repository's."""
    connection = MagicMock()
    insert_result = MagicMock()
    insert_result.fetchone.return_value = None
    owner_result = MagicMock()
    owner_result.fetchone.return_value = (None,)
    connection.execute.side_effect = [insert_result, owner_result]
    scope = RepositoryScope.from_values(
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        tenant_id="3a5d5de5-bf50-4527-8940-3de32a19cf49",
    )
    store = PostgresHarvesterStore(connection, repository_scope=scope)

    with pytest.raises(LegacyUnscopedHistoryError, match="predates repository scoping") as raised:
        store.append_git_commits([_commit("a" * 40, ["src/chips/compiler/retrieval.py"])])

    assert isinstance(raised.value, RepositoryScopeCollisionError)
    assert "different repository scope" not in str(raised.value)
    assert "CHIPS_REPOSITORY_ID" in str(raised.value)
    owner_statement, owner_params = connection.execute.call_args_list[1].args
    assert "repository_id" in str(owner_statement)
    assert owner_params == ("a" * 40,)


def test_postgres_store_scopes_truth_and_recovery_cursor_reads() -> None:
    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = []
    connection.execute.return_value.fetchone.return_value = None
    scope = RepositoryScope.from_values(
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        tenant_id="3a5d5de5-bf50-4527-8940-3de32a19cf49",
    )
    store = PostgresHarvesterStore(connection, repository_scope=scope)

    assert store.truth_commits() == []
    assert store.latest_ingested_sha() is None
    assert store.latest_ingested_commit_cursor() is None

    for call in connection.execute.call_args_list:
        assert len(call.args) == 2
        statement, params = call.args
        rendered = str(statement)
        assert "repository_id = %s" in rendered
        assert "tenant_id = %s" in rendered
        assert params == (str(scope.repository_id), scope.tenant_id)


def test_postgres_store_scopes_raw_truth_used_for_partial_rebuilds() -> None:
    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = []
    scope = RepositoryScope.from_values(
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        tenant_id="3a5d5de5-bf50-4527-8940-3de32a19cf49",
    )
    store = PostgresHarvesterStore(connection, repository_scope=scope)

    store.rebuild_defect_corpus_for_shas(["a" * 40])

    statement, params = connection.execute.call_args.args
    rendered = str(statement)
    assert "repository_id = %s" in rendered
    assert "tenant_id = %s" in rendered
    assert params == (["a" * 40], str(scope.repository_id), scope.tenant_id)


def test_harvester_table_classification_is_explicit_and_non_overlapping():
    assert TRUTH_TABLES == ("cortex_git_commits",)
    assert DERIVED_TABLES == (
        "cortex_defect_corpus",
        "cortex_cochange_pairs",
        "cortex_file_signals",
        "cortex_file_signal_snapshots",
    )
    assert set(TRUTH_TABLES).isdisjoint(DERIVED_TABLES)
    assert is_truth_table("cortex_git_commits") is True
    assert is_derived_table("cortex_defect_corpus") is True
    assert is_truth_table("cortex_defect_corpus") is False
    assert is_derived_table("cortex_git_commits") is False


@dataclass
class _FakeStore:
    appended_commits: list[list[CommitRecord]] = field(default_factory=list)
    rebuilt_defect_batches: list[list[CommitRecord]] = field(default_factory=list)
    rebuilt_defect_shas: list[list[str]] = field(default_factory=list)
    truth_commits_rows: list[CommitRecord] = field(default_factory=list)
    cleared_derived: int = 0
    merged_pairs: list[list[tuple[str, str, int]]] = field(default_factory=list)
    upserted_signals: list[dict] = field(default_factory=list)
    snapshots: list[dict] = field(default_factory=list)
    partner_freqs: dict[str, dict[str, float]] = field(default_factory=dict)
    pair_rows: dict[tuple[str, str], float] = field(default_factory=dict)
    partner_freq_calls: list[str] = field(default_factory=list)
    latest_cursor: IngestedCommitCursor | None = None
    commit_count: int = 0
    rollback_count: int = 0
    existing_shas: set[str] = field(default_factory=set)

    def append_git_commits(self, commits: list[CommitRecord]) -> list[CommitRecord]:
        self.appended_commits.append(commits)
        inserted = [commit for commit in commits if commit.sha not in self.existing_shas]
        self.existing_shas.update(commit.sha for commit in inserted)
        return inserted

    def rebuild_defect_corpus(self, commits: list[CommitRecord]) -> None:
        self.rebuilt_defect_batches.append(commits)

    def rebuild_defect_corpus_for_shas(self, shas: list[str]) -> None:
        self.rebuilt_defect_shas.append(shas)

    def merge_cochange_pairs(self, pairs: list[tuple[str, str, int]]) -> None:
        # Models cortex_cochange_pairs: one row per (file_a, file_b), summed.
        self.merged_pairs.append(pairs)
        for file_a, file_b, frequency in pairs:
            key = (file_a, file_b)
            self.pair_rows[key] = self.pair_rows.get(key, 0.0) + frequency

    def partner_frequencies(self, file_path: str) -> dict[str, float]:
        # Mirrors PostgresHarvesterStore.partner_frequencies over pair_rows.
        self.partner_freq_calls.append(file_path)
        if file_path in self.partner_freqs:
            return self.partner_freqs[file_path]
        partners: dict[str, float] = {}
        for (file_a, file_b), frequency in self.pair_rows.items():
            if file_path in (file_a, file_b):
                partners[file_b if file_a == file_path else file_a] = frequency
        return partners

    def upsert_file_signal(
        self,
        *,
        file_path: str,
        churn_score: float,
        cochange_entropy: float,
        generated_kind: str | None,
    ) -> None:
        self.upserted_signals.append(
            {
                "file_path": file_path,
                "churn_score": churn_score,
                "cochange_entropy": cochange_entropy,
                "generated_kind": generated_kind,
            }
        )

    def snapshot_file_signal(self, **kwargs) -> None:
        self.snapshots.append(kwargs)

    def latest_ingested_sha(self) -> str | None:
        return None

    def ingested_shas_among(self, shas: list[str]) -> set[str]:
        return set()

    def latest_ingested_commit_cursor(self) -> IngestedCommitCursor | None:
        return self.latest_cursor

    def file_signals_for_paths(
        self,
        files: list[str],
        tenant_id: str | None = None,
    ) -> list[tuple[str, float | None, float | None, str | None, int | None, int | None, datetime | None]]:
        return []

    def files_for_commit_sources(self, sources: list[str]) -> dict[str, list[str]]:
        return {}

    def cochanges_for_files(
        self,
        files: list[str],
        limit: int = 10,
        tenant_id: str | None = None,
    ) -> list[tuple[str, str, int, datetime | None]]:
        return []

    def test_cochanges_for_files(
        self,
        files: list[str],
        limit: int = 10,
        tenant_id: str | None = None,
    ) -> list[tuple[str, str, int, datetime | None]]:
        return []

    def test_file_signals(
        self,
        scope: str | None = None,
        limit: int = 20,
        tenant_id: str | None = None,
    ) -> list[tuple[str, float | None, float | None, str | None, int | None, int | None]]:
        return []

    def test_cochanges(
        self,
        scope: str | None = None,
        limit: int = 10,
        tenant_id: str | None = None,
    ) -> list[tuple[str, str, int]]:
        return []

    def truth_commits(self) -> list[CommitRecord]:
        return list(self.truth_commits_rows)

    def clear_derived_tables(self) -> None:
        self.cleared_derived += 1

    def commit(self) -> None:
        self.commit_count += 1

    def rollback(self) -> None:
        self.rollback_count += 1

    def execute(self, query: object) -> None:
        """An incidental helper must not make this complete store a connection."""


@dataclass
class _ExecuteOnlyConnection:
    executed_queries: list[object] = field(default_factory=list)

    def execute(self, query: object) -> None:
        self.executed_queries.append(query)


def test_git_ingestion_adapts_only_execute_only_connections():
    store = _FakeStore()
    connection = _ExecuteOnlyConnection()

    assert GitIngestion(store)._store is store
    assert isinstance(GitIngestion(connection)._store, PostgresHarvesterStore)


def test_git_ingestion_uses_store_boundary_for_truth_and_derived_writes():
    store = _FakeStore()
    ingestion = GitIngestion(store)
    signal = FileSignal(
        file_path="src/migrations/001_auth.py",
        churn_count=1,
        churn_score=0.8,
        cochange_entropy=0.0,
        generated_kind="scaffolded",
    )

    original = GitIngestion._compute_stored_cochange_entropy
    try:
        GitIngestion._compute_stored_cochange_entropy = lambda self, file_path, generated_kind, partner_frequencies: 0.0
        from chips.harvester.ingestion import GitReader

        original_compute = GitReader._compute_file_signals
        GitReader._compute_file_signals = lambda *args, **kwargs: [signal]
        try:
            commits = [_commit("abc123", [signal.file_path])]
            ingestion.ingest_commits(commits)
        finally:
            GitReader._compute_file_signals = original_compute
    finally:
        GitIngestion._compute_stored_cochange_entropy = original

    assert store.appended_commits == [[commits[0]]]
    assert store.rebuilt_defect_batches == []
    assert store.rebuilt_defect_shas == [["abc123"]]
    assert store.upserted_signals == [
        {
            "file_path": signal.file_path,
            "churn_score": 0.8,
            "cochange_entropy": 0.0,
            "generated_kind": "scaffolded",
        }
    ]
    assert store.snapshots[0]["basis_sha"] == "abc123"
    assert store.snapshots[0]["generated_kind"] == "scaffolded"
    assert store.snapshots[0]["fragility_complete"] is False
    assert store.snapshots[0]["fragility_inputs_missing"] == ["defect_history_count"]


def test_upsert_file_signals_memoizes_partner_frequencies_per_file_within_batch():
    # N+1 guard. Within a single ingest_commits batch, _upsert_cochange_pairs merges
    # ALL pairs BEFORE _upsert_file_signals runs, so the cochange table is static and
    # a file's entropy is identical across every commit it appears in. Reading
    # partner_frequencies once per (commit, file) is therefore pure redundancy — the
    # dominant cost on large repos (spacemate_chat_system: ~48k reads, ~4h). The read
    # must happen at most once per distinct file per batch.
    store = _FakeStore()
    ingestion = GitIngestion(store)
    commits = [
        _commit("c1", ["src/hot.py", "src/a.py"]),
        _commit("c2", ["src/hot.py", "src/b.py"]),
        _commit("c3", ["src/hot.py", "src/c.py"]),
    ]

    ingestion.ingest_commits(commits)

    from collections import Counter

    counts = Counter(store.partner_freq_calls)
    # hot.py changed in all three commits but must be read exactly once
    assert counts["src/hot.py"] == 1, counts
    # every distinct file read at most once
    assert all(v == 1 for v in counts.values()), counts


def _focal_history() -> list[CommitRecord]:
    return [
        _commit("e101", ["src/focal.py", "src/first_partner.py"]),
        _commit("e101b", ["src/focal.py", "src/first_partner.py"]),
        _commit("e102", ["src/focal.py", "src/second_partner.py"]),
        _commit("e102b", ["src/focal.py", "src/second_partner.py"]),
    ]


def _focal_entropy_by_sha(store: _FakeStore) -> dict[str, float]:
    return {
        s["basis_sha"]: s["cochange_entropy"]
        for s in store.snapshots
        if s["file_path"] == "src/focal.py"
    }


def test_snapshot_entropy_is_as_of_its_own_commit_not_the_end_of_its_batch():
    # H7: a snapshot at basis_sha must not see co-changes made after that commit.
    # Pairs reach the support threshold (2) only at e101b and e102b.
    store = _FakeStore()

    GitIngestion(store).ingest_commits(_focal_history())

    assert _focal_entropy_by_sha(store) == {"e101": 0.0, "e101b": 0.0, "e102": 0.0, "e102b": 1.0}
    assert [s["cochange_entropy"] for s in store.upserted_signals if s["file_path"] == "src/focal.py"][-1] == 1.0


def test_derived_signals_do_not_depend_on_batch_boundaries():
    # H7: truth stores commits, not batches, so a rebuild (one batch) must
    # reproduce what incremental batches wrote.
    one_batch = _FakeStore()
    GitIngestion(one_batch).ingest_commits(_focal_history())
    two_batches = _FakeStore()
    history = _focal_history()
    GitIngestion(two_batches).ingest_commits(history[:2])
    GitIngestion(two_batches).ingest_commits(history[2:])

    assert two_batches.snapshots == one_batch.snapshots
    assert two_batches.upserted_signals == one_batch.upserted_signals
    assert two_batches.pair_rows == one_batch.pair_rows


def _dated(sha: str, files: list[str], committed_at: str) -> CommitRecord:
    return CommitRecord(
        sha=sha, author="test", committed_at=committed_at, message=f"commit {sha}",
        files_changed=files,
    )


def test_fold_follows_commit_time_not_git_log_order():
    # Review B1: GitReader returns git log order, newest first. The fold must
    # run oldest first, the order truth_commits() gives a rebuild.
    oldest_first = [
        _dated("e101", ["src/focal.py", "src/first_partner.py"], "2026-05-12T12:00:00+00:00"),
        _dated("e101b", ["src/focal.py", "src/first_partner.py"], "2026-05-12T13:00:00+00:00"),
        # Same instant as e102b written in another offset: time, then sha, decides.
        _dated("e102", ["src/focal.py", "src/second_partner.py"], "2026-05-13T14:00:00+02:00"),
        _dated("e102b", ["src/focal.py", "src/second_partner.py"], "2026-05-13T12:00:00+00:00"),
    ]
    as_rebuilt = _FakeStore()
    GitIngestion(as_rebuilt).ingest_commits(oldest_first)
    as_polled = _FakeStore()
    GitIngestion(as_polled).ingest_commits(list(reversed(oldest_first)))

    assert _focal_entropy_by_sha(as_polled) == {"e101": 0.0, "e101b": 0.0, "e102": 0.0, "e102b": 1.0}
    assert as_polled.snapshots == as_rebuilt.snapshots
    assert as_polled.upserted_signals == as_rebuilt.upserted_signals


def test_in_memory_partner_fold_matches_the_stored_pairs_for_a_repeated_path():
    # H7 review: a commit that lists a path twice yields a self-pair (x, x). The
    # store counts it once; the in-memory fold must too, or batches diverge.
    history = [
        _commit("d1", ["src/x.py", "src/x.py", "src/y.py"]),
        _commit("d2", ["src/x.py", "src/y.py"]),
    ]
    one_batch = _FakeStore()
    GitIngestion(one_batch).ingest_commits(history)
    two_batches = _FakeStore()
    GitIngestion(two_batches).ingest_commits(history[:1])
    GitIngestion(two_batches).ingest_commits(history[1:])

    assert two_batches.snapshots == one_batch.snapshots


def test_reingesting_a_known_commit_does_not_fold_its_signals_again():
    # H6: replay_range re-reads commits that are already in cortex_git_commits.
    # Truth ignores them (ON CONFLICT), but cochange frequency and churn are
    # running sums, so folding the same commit twice double-counts it. Only
    # commits the truth write actually inserted may feed the derived sums.
    store = _FakeStore(existing_shas={"old"})
    ingestion = GitIngestion(store)
    known = _commit("old", ["src/a.py", "src/b.py"])
    fresh = _commit("new", ["src/c.py", "src/d.py"])

    ingestion.ingest_commits([known, fresh])

    merged_files = {path for batch in store.merged_pairs for pair in batch for path in pair[:2]}
    assert merged_files == {"src/c.py", "src/d.py"}
    assert {s["file_path"] for s in store.upserted_signals} == {"src/c.py", "src/d.py"}
    assert {s["basis_sha"] for s in store.snapshots} == {"new"}


def test_reingesting_only_known_commits_writes_no_derived_sums():
    store = _FakeStore(existing_shas={"old"})
    ingestion = GitIngestion(store)

    ingestion.ingest_commits([_commit("old", ["src/a.py", "src/b.py"])])

    assert [pair for batch in store.merged_pairs for pair in batch] == []
    assert store.upserted_signals == []
    assert store.snapshots == []


def test_upsert_file_signals_still_snapshots_every_commit_for_a_repeated_file():
    # Memoizing the read must NOT drop per-commit snapshots: a file in 3 commits
    # still gets 3 snapshots (one per basis_sha), all carrying the same entropy.
    store = _FakeStore()
    ingestion = GitIngestion(store)
    commits = [
        _commit("c1", ["src/hot.py"]),
        _commit("c2", ["src/hot.py"]),
        _commit("c3", ["src/hot.py"]),
    ]

    ingestion.ingest_commits(commits)

    hot_snaps = [s for s in store.snapshots if s["file_path"] == "src/hot.py"]
    assert sorted(s["basis_sha"] for s in hot_snaps) == ["c1", "c2", "c3"]
    assert len({s["cochange_entropy"] for s in hot_snaps}) == 1


def test_postgres_store_latest_ingested_sha_reads_truth_table():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = ("sha-last",)

    store = PostgresHarvesterStore(conn)

    assert store.latest_ingested_sha() == "sha-last"
    assert "FROM cortex_git_commits" in conn.execute.call_args.args[0]


def test_postgres_store_ingested_shas_among_reads_only_the_asked_shas():
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = [("a" * 40,)]

    store = PostgresHarvesterStore(conn)

    assert store.ingested_shas_among(["a" * 40, "b" * 40]) == {"a" * 40}
    statement, params = conn.execute.call_args.args
    assert "FROM cortex_git_commits" in statement and "sha = ANY(%s)" in statement
    assert params == (["a" * 40, "b" * 40],)


def test_postgres_store_ingested_shas_among_asks_nothing_for_no_shas():
    conn = MagicMock()

    assert PostgresHarvesterStore(conn).ingested_shas_among([]) == set()
    conn.execute.assert_not_called()


def test_postgres_store_ingested_shas_among_stays_in_its_repository_scope():
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = []
    scope = RepositoryScope(repository_id=UUID("11111111-1111-1111-1111-111111111111"), tenant_id="t1")

    PostgresHarvesterStore(conn, repository_scope=scope).ingested_shas_among(["a" * 40])

    statement, params = conn.execute.call_args.args
    assert "repository_id = %s AND tenant_id = %s" in statement.as_string(None)
    assert params == (["a" * 40], "11111111-1111-1111-1111-111111111111", "t1")


def test_postgres_store_latest_ingested_commit_cursor_reads_truth_table():
    committed_at = datetime(2026, 8, 9, 10, 30, tzinfo=timezone.utc)
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = ("sha-last", committed_at)

    store = PostgresHarvesterStore(conn)

    assert store.latest_ingested_commit_cursor() == IngestedCommitCursor(
        sha="sha-last",
        committed_at=committed_at,
    )
    assert "FROM cortex_git_commits" in conn.execute.call_args.args[0]


def test_postgres_store_latest_ingested_commit_cursor_returns_none_when_empty():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None

    store = PostgresHarvesterStore(conn)

    assert store.latest_ingested_commit_cursor() is None


def test_postgres_store_rebuild_defect_corpus_for_shas_reads_truth_then_writes_derived():
    conn = MagicMock()

    select_cursor = MagicMock()
    select_cursor.fetchall.return_value = [
        (
            "abc123",
            "Alice",
            "2026-06-20T00:00:00+00:00",
            "hotfix(auth): resolve incident ABC-123 closes #77",
            ["src/auth.py"],
        )
    ]
    insert_cursor = MagicMock()
    conn.execute.side_effect = [select_cursor, insert_cursor]

    store = PostgresHarvesterStore(conn)

    store.rebuild_defect_corpus_for_shas(["abc123"])

    select_sql, select_params = conn.execute.call_args_list[0].args
    insert_sql, insert_params = conn.execute.call_args_list[1].args

    assert "FROM cortex_git_commits" in select_sql
    assert select_params == (["abc123"],)
    assert "INSERT INTO cortex_defect_corpus" in insert_sql
    assert insert_params[0] == "abc123"
    assert insert_params[1] == ["#77", "ABC-123"]
    assert insert_params[5] is True
    assert insert_params[6] is True


def test_daemon_reads_latest_sha_through_store_boundary():
    conn = MagicMock()
    embedder = MagicMock()
    store = MagicMock()
    store.latest_ingested_sha.return_value = "prev-sha"

    from unittest.mock import patch

    with patch("chips.harvester.daemon.GitReader") as mock_reader_cls:
        mock_reader_cls.return_value.commits_since.return_value = []
        daemon = HarvesterDaemon(conn, embedder, repo_path=".", harvester_store=store)
        assert daemon.run_once() == 0

    store.latest_ingested_sha.assert_called_once_with()
    mock_reader_cls.return_value.commits_since.assert_called_once()


def test_rebuild_derived_from_truth_replays_the_complete_truth_batch():
    store = _FakeStore(
        truth_commits_rows=[
            _commit("abc001", ["src/a.py", "src/b.py"]),
            _commit("abc002", ["src/a.py"]),
        ]
    )
    ingestion = GitIngestion(store)

    original = GitIngestion._compute_stored_cochange_entropy
    try:
        GitIngestion._compute_stored_cochange_entropy = lambda self, file_path, generated_kind, partner_frequencies: 0.0
        from chips.harvester.ingestion import GitReader

        original_compute = GitReader._compute_file_signals
        GitReader._compute_file_signals = lambda *args, **kwargs: [
            FileSignal(
                file_path=kwargs.get("commits", args[1])[0].files_changed[0] if args else "src/a.py",
                churn_count=1,
                churn_score=1.0,
                cochange_entropy=0.0,
                generated_kind=None,
            )
        ]
        try:
            ingestion.rebuild_derived_from_truth()
        finally:
            GitReader._compute_file_signals = original_compute
    finally:
        GitIngestion._compute_stored_cochange_entropy = original

    assert store.cleared_derived == 1
    assert store.rebuilt_defect_shas == [["abc001", "abc002"]]
    assert [snap["basis_sha"] for snap in store.snapshots] == ["abc001", "abc002"]
    assert store.commit_count == 1
    assert store.rollback_count == 0


def test_rebuild_derived_from_truth_rolls_back_all_projection_changes_on_failure():
    store = _FakeStore(truth_commits_rows=[_commit("abc001", ["src/a.py", "src/b.py"])])
    ingestion = GitIngestion(store)
    store.merge_cochange_pairs = lambda pairs: (_ for _ in ()).throw(RuntimeError("pair failure"))

    with pytest.raises(RuntimeError, match="pair failure"):
        ingestion.rebuild_derived_from_truth()

    assert store.cleared_derived == 1
    assert store.commit_count == 0
    assert store.rollback_count == 1


def test_fold_rejects_a_commit_time_without_an_offset():
    # Review round 2: a naive time cannot be placed on truth's timeline (and
    # compared with an aware one it raises TypeError). GitReader reads git %aI, which always carries one.
    naive = _dated("n1", ["src/a.py", "src/b.py"], "2026-05-12T12:00:00")
    aware = _dated("n2", ["src/a.py", "src/b.py"], "2026-05-12T13:00:00+00:00")

    with pytest.raises(ValueError, match="no UTC offset"):
        GitIngestion(_FakeStore()).ingest_commits([aware, naive])
