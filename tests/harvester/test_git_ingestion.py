"""Git ingestion into DB tests."""

from uuid import UUID

import pytest

from chips.harvester.git_reader import CommitRecord
from chips.harvester.ingestion import GitIngestion
from chips.harvester.repository_scope import RepositoryScope
from chips.harvester.storage import (
    LegacyUnscopedHistoryError,
    PostgresHarvesterStore,
    RepositoryScopeCollisionError,
)
from chips.compiler.retrieval import retrieve_file_signals


def _make_commit(sha: str, files: list[str]) -> CommitRecord:
    return CommitRecord(
        sha=sha,
        author="test",
        committed_at="2026-05-10T12:00:00+00:00",
        message=f"commit {sha}",
        files_changed=files,
    )


def test_scoped_raw_git_truth_persists_scope_and_rejects_cross_repository_sha(conn):
    """Raw Git records are repository-scoped before compiler reads can use them."""
    tenant_id = UUID("45ef1f5d-69c1-4c17-b64a-1172c15b0851")
    scope = RepositoryScope.from_values(
        repository_id="d5d71284-94aa-4a8c-93ac-d1677e797c39",
        tenant_id=str(tenant_id),
    )
    other_scope = RepositoryScope.from_values(
        repository_id="ee1fa2b2-e565-495b-b4db-9f8d02f08ae4",
        tenant_id=str(tenant_id),
    )
    commit = _make_commit("scoped-raw-git-sha", ["src/safe.py"])

    store = PostgresHarvesterStore(conn, repository_scope=scope)
    store.append_git_commits([commit])
    store.commit()

    row = conn.execute(
        "SELECT repository_id, tenant_id FROM cortex_git_commits WHERE sha = %s",
        (commit.sha,),
    ).fetchone()
    assert row == (scope.repository_id, tenant_id)
    assert store.files_for_commit_sources([commit.sha]) == {commit.sha: ["src/safe.py"]}

    other_store = PostgresHarvesterStore(conn, repository_scope=other_scope)
    assert other_store.files_for_commit_sources([commit.sha]) == {}
    try:
        other_store.append_git_commits([commit])
    except RepositoryScopeCollisionError:
        other_store.rollback()
    else:
        raise AssertionError("a SHA must not move between repository scopes")

    persisted_scope = conn.execute(
        "SELECT repository_id FROM cortex_git_commits WHERE sha = %s",
        (commit.sha,),
    ).fetchone()
    assert persisted_scope == (scope.repository_id,)


def test_scoped_harvest_over_unscoped_legacy_history_names_the_legacy_rows(conn):
    """H5: a pre-scoping row is reported as legacy history, not another repository's SHA."""
    commit = _make_commit("legacy-unscoped-sha", ["src/legacy.py"])
    PostgresHarvesterStore(conn).append_git_commits([commit])
    scope = RepositoryScope.from_values(
        repository_id="3f0e8a51-2b7c-4c55-9d1e-6a4b2c8f7e10",
        tenant_id=None,
    )
    store = PostgresHarvesterStore(conn, repository_scope=scope)

    try:
        store.append_git_commits([commit])
    except LegacyUnscopedHistoryError as exc:
        assert "predates repository scoping" in str(exc)
        store.rollback()
    else:
        raise AssertionError("a scoped harvest must not adopt an unscoped legacy SHA")


def test_ingest_commit_stored_in_db(conn):
    ingestion = GitIngestion(conn)
    commit = _make_commit("abc001", ["src/a.py", "src/b.py"])

    ingestion.ingest_commits([commit])

    row = conn.execute(
        "SELECT sha, author FROM cortex_git_commits WHERE sha = 'abc001'"
    ).fetchone()
    assert row is not None
    assert row[0] == "abc001"


def test_ingest_returns_only_the_commits_new_to_truth(conn):
    ingestion = GitIngestion(conn)
    first = _make_commit("abc0n1", ["src/a.py"])
    second = _make_commit("abc0n2", ["src/b.py"])

    assert ingestion.ingest_commits([first]) == [first]
    assert ingestion.ingest_commits([first, second]) == [second]
    assert ingestion.ingest_commits([]) == []


def test_ingest_is_idempotent(conn):
    ingestion = GitIngestion(conn)
    commit = _make_commit("abc002", ["src/a.py"])

    ingestion.ingest_commits([commit])
    ingestion.ingest_commits([commit])

    rows = conn.execute(
        "SELECT sha FROM cortex_git_commits WHERE sha = 'abc002'"
    ).fetchall()
    assert len(rows) == 1


def test_ingest_writes_cochange_pairs(conn):
    ingestion = GitIngestion(conn)
    commit = _make_commit("abc003", ["src/checkout.py", "src/test_checkout.py"])

    ingestion.ingest_commits([commit])

    rows = conn.execute(
        "SELECT file_a, file_b, frequency FROM cortex_cochange_pairs "
        "WHERE (file_a = 'src/checkout.py' AND file_b = 'src/test_checkout.py') "
        "OR (file_a = 'src/test_checkout.py' AND file_b = 'src/checkout.py')"
    ).fetchall()
    assert len(rows) == 1
    assert rows[0][2] == 1


def test_ingest_increments_cochange_frequency(conn):
    ingestion = GitIngestion(conn)
    c1 = _make_commit("abc004", ["src/x.py", "src/y.py"])
    c2 = _make_commit("abc005", ["src/x.py", "src/y.py"])

    ingestion.ingest_commits([c1, c2])

    rows = conn.execute(
        "SELECT frequency FROM cortex_cochange_pairs "
        "WHERE (file_a = 'src/x.py' AND file_b = 'src/y.py') "
        "OR (file_a = 'src/y.py' AND file_b = 'src/x.py')"
    ).fetchall()
    assert rows[0][0] == 2


def _derived_sums(conn, file_a: str, file_b: str) -> tuple:
    frequency = conn.execute(
        "SELECT frequency FROM cortex_cochange_pairs "
        "WHERE (file_a = %s AND file_b = %s) OR (file_a = %s AND file_b = %s)",
        (file_a, file_b, file_b, file_a),
    ).fetchone()
    churn = conn.execute(
        "SELECT churn_score FROM cortex_file_signals WHERE file_path = %s",
        (file_a,),
    ).fetchone()
    snapshots = conn.execute(
        "SELECT count(*) FROM cortex_file_signal_snapshots WHERE file_path = %s",
        (file_a,),
    ).fetchone()
    return frequency[0], churn[0], snapshots[0]


def test_reingesting_a_known_commit_does_not_double_count_derived_sums(conn):
    """H6: replay re-reads commits already in truth; the sums must not grow."""
    ingestion = GitIngestion(conn)
    commit = _make_commit("h6-unscoped", ["src/h6_a.py", "src/h6_b.py"])

    ingestion.ingest_commits([commit])
    first = _derived_sums(conn, "src/h6_a.py", "src/h6_b.py")
    ingestion.ingest_commits([commit])

    assert first[0] == 1
    assert _derived_sums(conn, "src/h6_a.py", "src/h6_b.py") == first


def test_scoped_reingest_of_a_known_commit_does_not_double_count_derived_sums(conn):
    """H6 on the scoped path, where the no-op DO UPDATE still returns the row."""
    scope = RepositoryScope.from_values(
        repository_id="6c0f7d8e-3b8b-4f0e-9a51-2d7f0f6a6b16",
        tenant_id="45ef1f5d-69c1-4c17-b64a-1172c15b0851",
    )
    ingestion = GitIngestion(PostgresHarvesterStore(conn, repository_scope=scope))
    commit = _make_commit("h6-scoped", ["src/h6_c.py", "src/h6_d.py"])

    ingestion.ingest_commits([commit])
    first = _derived_sums(conn, "src/h6_c.py", "src/h6_d.py")
    ingestion.ingest_commits([commit])

    assert first[0] == 1
    assert _derived_sums(conn, "src/h6_c.py", "src/h6_d.py") == first


def test_ingest_updates_file_signals(conn):
    ingestion = GitIngestion(conn)
    c1 = _make_commit("abc006", ["src/hot.py", "src/cold.py"])
    c2 = _make_commit("abc007", ["src/hot.py"])

    ingestion.ingest_commits([c1, c2])

    row = conn.execute(
        "SELECT churn_score FROM cortex_file_signals WHERE file_path = 'src/hot.py'"
    ).fetchone()
    assert row is not None
    assert row[0] > 0


def test_ingest_persists_cochange_entropy_for_scattered_files(conn):
    ingestion = GitIngestion(conn)
    # Each partner co-changes with hot.py twice so it clears the co-change support
    # threshold (open decision #2: min support 2). A single shared commit is noise
    # and is deliberately excluded from the entropy signal.
    commits = [
        _make_commit("abc010", ["src/hot.py", "src/a.py"]),
        _make_commit("abc010b", ["src/hot.py", "src/a.py"]),
        _make_commit("abc011", ["src/hot.py", "src/b.py"]),
        _make_commit("abc011b", ["src/hot.py", "src/b.py"]),
        _make_commit("abc012", ["src/hot.py", "src/c.py"]),
        _make_commit("abc012b", ["src/hot.py", "src/c.py"]),
    ]

    ingestion.ingest_commits(commits)

    row = conn.execute(
        "SELECT cochange_entropy FROM cortex_file_signals WHERE file_path = 'src/hot.py'"
    ).fetchone()
    assert row is not None
    assert row[0] > 0


def test_ingest_marks_generated_kind_and_snapshots_it(conn):
    ingestion = GitIngestion(conn)
    commit = _make_commit("abc013", ["src/migrations/001_auth.py", "src/auth.py"])

    ingestion.ingest_commits([commit])

    signal_row = conn.execute(
        "SELECT generated_kind, cochange_entropy "
        "FROM cortex_file_signals WHERE file_path = 'src/migrations/001_auth.py'"
    ).fetchone()
    snapshot_row = conn.execute(
        "SELECT basis_sha, generated_kind, fragility_complete, fragility_inputs_missing "
        "FROM cortex_file_signal_snapshots WHERE file_path = 'src/migrations/001_auth.py'"
    ).fetchone()
    assert signal_row == ("scaffolded", 0.0)
    assert snapshot_row[0] == "abc013"
    assert snapshot_row[1] == "scaffolded"
    assert snapshot_row[2] is False
    assert "defect_history_count" in snapshot_row[3]


def test_ingest_captures_raw_defect_corpus_evidence(conn):
    ingestion = GitIngestion(conn)
    commit = CommitRecord(
        sha="abc008",
        author="test",
        committed_at="2026-05-10T12:00:00+00:00",
        message="hotfix(auth): resolve incident ABC-123 closes #77",
        files_changed=["src/auth.py"],
    )

    ingestion.ingest_commits([commit])

    row = conn.execute(
        "SELECT issue_refs, has_hotfix_keyword, has_incident_keyword, revert_of_sha "
        "FROM cortex_defect_corpus WHERE sha = 'abc008'"
    ).fetchone()
    assert row is not None
    assert row[0] == ["#77", "ABC-123"]
    assert row[1] is True
    assert row[2] is True
    assert row[3] is None


def test_ingest_captures_revert_linkage_for_defect_corpus(conn):
    ingestion = GitIngestion(conn)
    commit = CommitRecord(
        sha="abc009",
        author="test",
        committed_at="2026-05-10T12:00:00+00:00",
        message='Revert "break auth"\n\nThis reverts commit 0123456789abcdef0123456789abcdef01234567.',
        files_changed=["src/auth.py"],
    )

    ingestion.ingest_commits([commit])

    row = conn.execute(
        "SELECT revert_of_sha FROM cortex_defect_corpus WHERE sha = 'abc009'"
    ).fetchone()
    assert row is not None
    assert row[0] == "0123456789abcdef0123456789abcdef01234567"


def test_retrieve_file_signals_uses_high_precision_defect_rule(conn):
    ingestion = GitIngestion(conn)
    non_defect = CommitRecord(
        sha="abc014",
        author="test",
        committed_at="2026-05-10T12:00:00+00:00",
        message="refs #88 only",
        files_changed=["src/auth.py"],
    )
    true_defect = CommitRecord(
        sha="abc015",
        author="test",
        committed_at="2026-05-11T12:00:00+00:00",
        message="bugfix(auth): closes #77",
        files_changed=["src/auth.py"],
    )

    ingestion.ingest_commits([non_defect, true_defect])

    result = retrieve_file_signals(conn, ["src/auth.py"])
    assert result[0]["defect_history_count"] == 1
    assert result[0]["yield_score"]["mode"] == "raw"
    assert result[0]["assay"]["purity"]["score"] == 1.0


def test_defect_corpus_is_rebuildable_from_git_commits(conn):
    ingestion = GitIngestion(conn)
    commits = [
        CommitRecord(
            sha="abc016",
            author="test",
            committed_at="2026-05-12T12:00:00+00:00",
            message="hotfix(auth): resolve incident ABC-123 closes #77",
            files_changed=["src/auth.py"],
        ),
        CommitRecord(
            sha="abc017",
            author="test",
            committed_at="2026-05-13T12:00:00+00:00",
            message='Revert "break auth"\n\nThis reverts commit 0123456789abcdef0123456789abcdef01234567.',
            files_changed=["src/auth.py"],
        ),
    ]

    ingestion.ingest_commits(commits)

    original_rows = conn.execute(
        """
        SELECT
            sha,
            issue_refs,
            revert_of_sha,
            has_bug_keyword,
            has_defect_keyword,
            has_hotfix_keyword,
            has_incident_keyword
        FROM cortex_defect_corpus
        WHERE sha IN ('abc016', 'abc017')
        ORDER BY sha
        """
    ).fetchall()

    conn.execute("DELETE FROM cortex_defect_corpus WHERE sha IN ('abc016', 'abc017')")

    PostgresHarvesterStore(conn).rebuild_defect_corpus_for_shas(["abc016", "abc017"])

    rebuilt_rows = conn.execute(
        """
        SELECT
            sha,
            issue_refs,
            revert_of_sha,
            has_bug_keyword,
            has_defect_keyword,
            has_hotfix_keyword,
            has_incident_keyword
        FROM cortex_defect_corpus
        WHERE sha IN ('abc016', 'abc017')
        ORDER BY sha
        """
    ).fetchall()

    assert rebuilt_rows == original_rows


def test_all_derived_tables_are_rebuildable_from_git_commits(conn):
    ingestion = GitIngestion(conn)
    commits = [
        CommitRecord(
            sha="abc101",
            author="test",
            committed_at="2026-05-12T12:00:00+00:00",
            message="fix(auth): closes #201",
            files_changed=["src/auth.py", "src/session.py"],
        ),
        CommitRecord(
            sha="abc102",
            author="test",
            committed_at="2026-05-13T12:00:00+00:00",
            message="hotfix(auth): incident ABC-202",
            files_changed=["src/auth.py"],
        ),
    ]

    ingestion.ingest_commits(commits)

    original_defects = conn.execute(
        """
        SELECT sha, issue_refs, revert_of_sha, has_bug_keyword, has_defect_keyword,
               has_hotfix_keyword, has_incident_keyword
        FROM cortex_defect_corpus
        WHERE sha IN ('abc101', 'abc102')
        ORDER BY sha
        """
    ).fetchall()
    original_pairs = conn.execute(
        """
        SELECT file_a, file_b, frequency
        FROM cortex_cochange_pairs
        WHERE (file_a = 'src/auth.py' AND file_b = 'src/session.py')
           OR (file_a = 'src/session.py' AND file_b = 'src/auth.py')
        ORDER BY file_a, file_b
        """
    ).fetchall()
    original_signals = conn.execute(
        """
        SELECT file_path, churn_score, cochange_entropy, generated_kind
        FROM cortex_file_signals
        WHERE file_path IN ('src/auth.py', 'src/session.py')
        ORDER BY file_path
        """
    ).fetchall()
    original_snapshots = conn.execute(
        """
        SELECT basis_sha, file_path, churn_score, cochange_entropy, generated_kind,
               fragility, fragility_complete, fragility_inputs_present, fragility_inputs_missing
        FROM cortex_file_signal_snapshots
        WHERE basis_sha IN ('abc101', 'abc102')
        ORDER BY basis_sha, file_path
        """
    ).fetchall()

    conn.execute("DELETE FROM cortex_defect_corpus")
    conn.execute("DELETE FROM cortex_cochange_pairs")
    conn.execute("DELETE FROM cortex_file_signals")
    conn.execute("DELETE FROM cortex_file_signal_snapshots")

    GitIngestion(PostgresHarvesterStore(conn)).rebuild_derived_from_truth()

    rebuilt_defects = conn.execute(
        """
        SELECT sha, issue_refs, revert_of_sha, has_bug_keyword, has_defect_keyword,
               has_hotfix_keyword, has_incident_keyword
        FROM cortex_defect_corpus
        WHERE sha IN ('abc101', 'abc102')
        ORDER BY sha
        """
    ).fetchall()
    rebuilt_pairs = conn.execute(
        """
        SELECT file_a, file_b, frequency
        FROM cortex_cochange_pairs
        WHERE (file_a = 'src/auth.py' AND file_b = 'src/session.py')
           OR (file_a = 'src/session.py' AND file_b = 'src/auth.py')
        ORDER BY file_a, file_b
        """
    ).fetchall()
    rebuilt_signals = conn.execute(
        """
        SELECT file_path, churn_score, cochange_entropy, generated_kind
        FROM cortex_file_signals
        WHERE file_path IN ('src/auth.py', 'src/session.py')
        ORDER BY file_path
        """
    ).fetchall()
    rebuilt_snapshots = conn.execute(
        """
        SELECT basis_sha, file_path, churn_score, cochange_entropy, generated_kind,
               fragility, fragility_complete, fragility_inputs_present, fragility_inputs_missing
        FROM cortex_file_signal_snapshots
        WHERE basis_sha IN ('abc101', 'abc102')
        ORDER BY basis_sha, file_path
        """
    ).fetchall()

    assert rebuilt_defects == original_defects
    assert rebuilt_pairs == original_pairs
    assert rebuilt_signals == original_signals
    assert rebuilt_snapshots == original_snapshots


def test_rebuild_reproduces_as_of_commit_entropy_across_batch_boundaries(conn):
    """Rebuild from truth matches incremental batches: snapshots are as of their commit."""
    ingestion = GitIngestion(conn)
    commits = [
        CommitRecord(
            sha="entropy101",
            author="test",
            committed_at="2026-05-12T12:00:00+00:00",
            message="feat: first related change",
            files_changed=["src/focal.py", "src/first_partner.py"],
        ),
        CommitRecord(
            sha="entropy101b",
            author="test",
            committed_at="2026-05-12T13:00:00+00:00",
            message="feat: first related change follow-up",
            files_changed=["src/focal.py", "src/first_partner.py"],
        ),
        CommitRecord(
            sha="entropy102",
            author="test",
            committed_at="2026-05-13T12:00:00+00:00",
            message="feat: second related change",
            files_changed=["src/focal.py", "src/second_partner.py"],
        ),
        CommitRecord(
            sha="entropy102b",
            author="test",
            committed_at="2026-05-13T13:00:00+00:00",
            message="feat: second related change follow-up",
            files_changed=["src/focal.py", "src/second_partner.py"],
        ),
    ]

    # Two incremental batches; truth does not record where they split.
    ingestion.ingest_commits(commits[:2])
    ingestion.ingest_commits(commits[2:])
    snapshot_query = """
        SELECT basis_sha, file_path, churn_score, cochange_entropy, fragility
        FROM cortex_file_signal_snapshots
        WHERE basis_sha LIKE 'entropy10%%'
        ORDER BY basis_sha, file_path
    """
    signal_query = """
        SELECT file_path, churn_score, cochange_entropy
        FROM cortex_file_signals
        WHERE file_path IN ('src/focal.py', 'src/first_partner.py', 'src/second_partner.py')
        ORDER BY file_path
    """
    incremental_snapshots = conn.execute(snapshot_query).fetchall()
    incremental_signals = conn.execute(signal_query).fetchall()
    focal_entropy = {
        row[0]: row[3] for row in incremental_snapshots if row[1] == "src/focal.py"
    }

    GitIngestion(PostgresHarvesterStore(conn)).rebuild_derived_from_truth()

    # H7: each snapshot is as of its own commit (pairs reach support 2 only at
    # the "b" commits), so one rebuild batch reproduces the two batches exactly.
    assert focal_entropy == {
        "entropy101": 0.0,
        "entropy101b": 0.0,
        "entropy102": 0.0,
        "entropy102b": 1.0,
    }
    assert conn.execute(snapshot_query).fetchall() == incremental_snapshots
    assert conn.execute(signal_query).fetchall() == incremental_signals

@pytest.mark.xfail(
    strict=True,
    reason=(
        "L21: batches fold in (committed_at, sha) order but pages are cut in topo "
        "order, so a later-dated commit ingested first changes earlier-dated "
        "snapshots; a rebuild folds all of truth by date. Fix: fold by ingestion "
        "order (needs an ingested_seq migration)."
    ),
)
def test_rebuild_matches_incremental_when_a_later_dated_batch_is_ingested_first(conn):
    # Review R2 (apply-sop-builder): a side-branch commit dated after main-line
    # commits can sort before them in topo order and land in an earlier page.
    def commit(sha: str, when: str, partner: str) -> CommitRecord:
        return CommitRecord(
            sha=sha,
            author="test",
            committed_at=when,
            message=f"feat: {sha}",
            files_changed=["src/skew_focal.py", f"src/{partner}.py"],
        )

    later = [
        commit("skew202", "2026-05-13T12:00:00+00:00", "second"),
        commit("skew202b", "2026-05-13T13:00:00+00:00", "second"),
    ]
    earlier = [
        commit("skew201", "2026-05-12T12:00:00+00:00", "first"),
        commit("skew201b", "2026-05-12T13:00:00+00:00", "first"),
    ]
    ingestion = GitIngestion(conn)
    ingestion.ingest_commits(later)  # page 1 in topo order
    ingestion.ingest_commits(earlier)  # page 2
    snapshot_query = """
        SELECT basis_sha, file_path, churn_score, cochange_entropy, fragility
        FROM cortex_file_signal_snapshots
        WHERE basis_sha LIKE 'skew20%%'
        ORDER BY basis_sha, file_path
    """
    incremental = conn.execute(snapshot_query).fetchall()

    GitIngestion(PostgresHarvesterStore(conn)).rebuild_derived_from_truth()

    assert conn.execute(snapshot_query).fetchall() == incremental
