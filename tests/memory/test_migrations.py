"""RED: schema migration tests — all must fail before migrations exist."""


def test_pgvector_extension_installed(conn):
    row = conn.execute(
        "SELECT extname FROM pg_extension WHERE extname = 'vector'"
    ).fetchone()
    assert row is not None, "pgvector extension not installed"


def test_cortex_memories_table_exists(conn):
    row = conn.execute(
        "SELECT 1 FROM information_schema.tables "
        "WHERE table_name = 'cortex_memories'"
    ).fetchone()
    assert row is not None


def test_cortex_memories_required_columns(conn):
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'cortex_memories'"
    ).fetchall()
    cols = {r[0] for r in rows}
    required = {
        "id", "tenant_id", "type", "scope", "content", "tags",
        "evidence_refs", "confidence", "source", "author",
        "created_at", "updated_at", "archived_at", "embedding",
    }
    assert required <= cols, f"Missing columns: {required - cols}"


def test_cortex_memories_hnsw_index_exists(conn):
    row = conn.execute(
        "SELECT indexname FROM pg_indexes "
        "WHERE tablename = 'cortex_memories' AND indexname = 'cortex_memories_hnsw'"
    ).fetchone()
    assert row is not None, "HNSW index not found"


def test_cortex_memories_type_constraint(conn):
    try:
        conn.execute(
            "INSERT INTO cortex_memories (type, scope, content) "
            "VALUES ('invalid_type', 'test', 'test')"
        )
        assert False, "Should have raised constraint violation"
    except Exception as e:
        assert "check" in str(e).lower() or "constraint" in str(e).lower()


def test_cortex_git_commits_table_exists(conn):
    row = conn.execute(
        "SELECT 1 FROM information_schema.tables "
        "WHERE table_name = 'cortex_git_commits'"
    ).fetchone()
    assert row is not None


def test_cortex_git_commits_has_repository_scope_columns_and_lookup_index(conn):
    columns = {
        row[0]
        for row in conn.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'cortex_git_commits'
            """
        ).fetchall()
    }
    assert {"repository_id", "tenant_id", "sha"}.issubset(columns)

    indexes = {
        row[0]
        for row in conn.execute(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE tablename = 'cortex_git_commits'
            """
        ).fetchall()
    }
    assert "cortex_git_commits_repository_tenant_sha" in indexes


def test_cortex_cochange_pairs_table_exists(conn):
    row = conn.execute(
        "SELECT 1 FROM information_schema.tables "
        "WHERE table_name = 'cortex_cochange_pairs'"
    ).fetchone()
    assert row is not None


def test_cortex_file_signals_table_exists(conn):
    row = conn.execute(
        "SELECT 1 FROM information_schema.tables "
        "WHERE table_name = 'cortex_file_signals'"
    ).fetchone()
    assert row is not None


def test_cortex_briefs_table_exists(conn):
    row = conn.execute(
        "SELECT 1 FROM information_schema.tables "
        "WHERE table_name = 'cortex_briefs'"
    ).fetchone()
    assert row is not None


def test_cortex_briefs_has_brief_id_primary_key(conn):
    row = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'cortex_briefs' AND column_name = 'brief_id'"
    ).fetchone()
    assert row is not None


def test_cortex_harvester_status_table_exists(conn):
    row = conn.execute(
        "SELECT 1 FROM information_schema.tables "
        "WHERE table_name = 'cortex_harvester_status'"
    ).fetchone()
    assert row is not None


def test_cortex_harvester_status_required_columns(conn):
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'cortex_harvester_status'"
    ).fetchall()
    cols = {r[0] for r in rows}
    required = {
        "status_key",
        "last_started_at",
        "last_finished_at",
        "last_succeeded_at",
        "last_failed_at",
        "consecutive_failures",
        "last_error",
        "last_run_result",
        "poll_interval_seconds",
        "updated_at",
        "active_run_id",
        "last_heartbeat_at",
    }
    assert required <= cols, f"Missing columns: {required - cols}"


def test_cortex_harvester_replay_checkpoints_required_columns(conn):
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'cortex_harvester_replay_checkpoints'"
    ).fetchall()
    cols = {row[0] for row in rows}
    required = {
        "run_id",
        "start_exclusive_sha",
        "end_inclusive_sha",
        "max_commits",
        "attempt_number",
        "status",
        "failure_reason",
        "remediation",
        "started_at",
        "finished_at",
        "updated_at",
    }
    assert required <= cols, f"Missing columns: {required - cols}"


def test_cortex_verification_lifecycle_events_required_columns(conn):
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'cortex_verification_lifecycle_events'"
    ).fetchall()
    columns = {row[0] for row in rows}
    required = {
        "event_id",
        "verification_id",
        "brief_id",
        "tenant_id",
        "event_index",
        "state",
        "source_artifact_ids",
        "verification_payload",
        "outcome_id",
        "created_at",
    }
    assert required <= columns, f"Missing columns: {required - columns}"


def test_cortex_constraint_supersessions_required_columns(conn):
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'cortex_constraint_supersessions'"
    ).fetchall()
    columns = {row[0] for row in rows}
    required = {
        "id",
        "superseded_constraint_id",
        "replacement_constraint_id",
        "tenant_id",
        "source_ref",
        "created_at",
    }
    assert required <= columns, f"Missing columns: {required - columns}"


def test_constraint_candidates_have_source_outcome_provenance_column(conn):
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'cortex_constraint_candidates'"
    ).fetchall()
    columns = {row[0] for row in rows}
    assert "source_brief_outcome_id" in columns


def test_verifier_and_evidence_bundle_columns_exist(conn):
    outcome_columns = {
        row[0]
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'cortex_brief_outcomes'"
        ).fetchall()
    }
    brief_columns = {
        row[0]
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'cortex_briefs'"
        ).fetchall()
    }

    assert "verification_payload" in outcome_columns
    assert "evidence_bundle" in brief_columns


def test_cortex_brief_reviews_table_has_advisory_contract_columns(conn):
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'cortex_brief_reviews'"
    ).fetchall()
    columns = {row[0] for row in rows}

    required = {
        "id",
        "brief_id",
        "tenant_id",
        "reviewer",
        "verdict",
        "relevance",
        "completeness",
        "clarity",
        "constraint_safety",
        "cited_evidence_ids",
        "findings",
        "idempotency_key",
        "created_at",
    }
    assert required <= columns, f"Missing columns: {required - columns}"


def test_cortex_learning_replay_events_has_immutable_replay_inputs(conn):
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'cortex_learning_replay_events'"
    ).fetchall()
    columns = {row[0] for row in rows}

    required = {
        "event_id",
        "outcome_id",
        "brief_id",
        "tenant_id",
        "decision_id",
        "status",
        "reason",
        "decision_policy_version",
        "learning_policy",
        "reward_inputs",
        "retrieved_memories",
        "ranked_signals",
        "hypothesis_payload",
        "created_at",
    }
    assert required <= columns, f"Missing columns: {required - columns}"
