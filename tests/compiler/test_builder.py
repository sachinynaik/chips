from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import pytest

from chips.compiler.builder import BriefBuilder
from chips.compiler.models import ContextBrief, SourceStatus


def _make_embedder(vector: list[float] | None = None) -> MagicMock:
    embedder = MagicMock()
    embedder.embed.return_value = vector or [0.1] * 768
    return embedder


def _make_compressor(output: str = "compressed context") -> MagicMock:
    compressor = MagicMock()
    compressor.compress.return_value = output
    compressor.compress_with_trace.return_value = (output, [])
    return compressor


def test_build_returns_context_brief(conn):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor())
    brief = builder.build("fix the login crash")
    assert isinstance(brief, ContextBrief)


def test_build_sets_task(conn):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor())
    brief = builder.build("add dark mode")
    assert brief.task == "add dark mode"


def test_build_sets_task_kind(conn):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor())
    brief = builder.build("fix the broken pipeline")
    assert brief.task_kind == "bugfix"


def test_build_passes_replay_root_to_structural_retrieval(conn, tmp_path):
    with patch("chips.compiler.builder.retrieve_structural", return_value=[]) as structural:
        BriefBuilder(conn, _make_embedder(), _make_compressor()).build(
            "fix the login crash",
            files=["src/auth.py"],
            repo_root=tmp_path,
        )

    # With no code-shaped term, task words are tried; when none names a real
    # symbol, the unanchored first-declarations fallback must still run.
    assert structural.call_count == 2
    assert structural.call_args_list[0] == call(
        ["src/auth.py"], base_path=tmp_path, anchor_names=["fix", "the", "login", "crash"],
    )
    assert structural.call_args_list[-1] == call(["src/auth.py"], base_path=tmp_path)


def test_build_tries_code_shaped_task_symbols_then_falls_back(conn, tmp_path):
    with patch("chips.compiler.builder.retrieve_structural", return_value=[]) as structural:
        BriefBuilder(conn, _make_embedder(), _make_compressor()).build(
            "fix the crash in authenticate_user",
            files=["src/auth.py"],
            repo_root=tmp_path,
        )

    assert structural.call_count == 2
    # A code-shaped task symbol is tried first; when it names no real symbol,
    # the unanchored first-declarations fallback must still run.
    assert structural.call_args_list[0] == call(
        ["src/auth.py"], base_path=tmp_path, anchor_names=["authenticate_user"],
    )
    assert structural.call_args_list[-1] == call(["src/auth.py"], base_path=tmp_path)


def test_clean_revision_is_checked_once_per_file_set(conn, tmp_path):
    """A3: explicit files and structural retrieval share one clean-revision check."""
    item = {"item_id": "struct:src/auth.py:login", "text": "def login(): ...", "file": "src/auth.py",
            "start_line": 1, "end_line": 1, "source_quote": "def login(): ...", "kind": "function",
            "callees": []}
    with patch("chips.compiler.builder.retrieve_structural", return_value=[item]), patch(
        "chips.compiler.builder.current_clean_revision", return_value="b" * 40,
    ) as clean:
        BriefBuilder(conn, _make_embedder(), _make_compressor()).build(
            "fix login", files=["src/auth.py"], repo_root=tmp_path,
        )

    assert clean.call_count == 1


def test_identical_memories_from_different_rows_are_one_evidence_item(conn):
    """S2: the same source fact stored twice must not appear twice."""
    memory = {"type": "decision", "content": "Use per-item proof", "source": "git",
              "evidence_refs": [], "scope": None, "confidence": 0.9}
    rows = [{**memory, "id": "11111111-1111-1111-1111-111111111111", "score": 0.8},
            {**memory, "id": "22222222-2222-2222-2222-222222222222", "score": 0.7}]
    with patch("chips.compiler.builder.retrieve_memories", return_value=rows):
        brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build("adopt per-item proof")

    memory_items = [e for e in brief.evidence_bundle.evidence if e.kind == "memory"]
    assert len(memory_items) == 1


def test_build_records_latency(conn):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor())
    brief = builder.build("refactor the auth module")
    assert brief.latency_ms >= 0


def test_build_persists_to_db(conn):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor("summary text"))
    brief = builder.build("implement retry logic")
    row = conn.execute(
        "SELECT task, compressed_context FROM cortex_briefs WHERE brief_id = %s",
        (str(brief.brief_id),),
    ).fetchone()
    assert row is not None
    assert row[0] == "implement retry logic"
    assert row[1] == "summary text"


def test_build_assigns_unique_brief_ids(conn):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor())
    b1 = builder.build("task one")
    b2 = builder.build("task two")
    assert b1.brief_id != b2.brief_id


def test_build_with_scope(conn):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor())
    brief = builder.build("fix crash", scope="auth")
    assert brief.scope == "auth"


# ── Diffs evidence fusion ─────────────────────────────────────────────────────

def _fake_diff(sha="abc123"):
    return {
        "sha": sha,
        "message": "fix auth flow",
        "author": "dev",
        "committed_at": "2026-05-01T00:00:00+00:00",
        "files_changed": ["src/auth/service.py"],
        "cochange_pairs": [],
    }


def test_build_calls_retrieve_diffs(conn):
    with patch("chips.compiler.builder.retrieve_diffs", return_value=[]) as mock_diffs:
        BriefBuilder(conn, _make_embedder(), _make_compressor()).build("fix auth", scope="auth")
    mock_diffs.assert_called_once()


def test_build_passes_scope_to_retrieve_diffs(conn):
    with patch("chips.compiler.builder.retrieve_diffs", return_value=[]) as mock_diffs:
        BriefBuilder(conn, _make_embedder(), _make_compressor()).build("fix auth", scope="payments")
    _, kwargs = mock_diffs.call_args
    assert kwargs.get("scope") == "payments"


def test_build_includes_diffs_in_retrieved_items(conn):
    diff = _fake_diff("sha_retrieved")
    with patch("chips.compiler.builder.retrieve_diffs", return_value=[diff]):
        brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build("fix auth")
    assert diff in brief.retrieved.diffs


def test_build_includes_diff_in_ranked_signals(conn):
    with patch("chips.compiler.builder.retrieve_diffs", return_value=[_fake_diff("sha_ranked")]):
        brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build("fix auth")
    item_types = {s.item_type for s in brief.ranked_signals}
    assert "diff" in item_types


def test_build_persists_retrieved_diffs(conn):
    diff = _fake_diff("sha_persisted")
    with patch("chips.compiler.builder.retrieve_diffs", return_value=[diff]):
        brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build("fix auth")
    row = conn.execute(
        "SELECT retrieved_diffs FROM cortex_briefs WHERE brief_id = %s",
        (str(brief.brief_id),),
    ).fetchone()
    assert row is not None
    stored = row[0]
    assert isinstance(stored, list)
    assert stored[0]["sha"] == "sha_persisted"


# ── Gap 5: tenant_id threading ────────────────────────────────────────────────

_TENANT = "aaaaaaaa-0000-0000-0000-000000000001"


def test_build_stores_tenant_id_in_brief(conn):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor())
    brief = builder.build("fix crash", tenant_id=_TENANT)
    assert brief.tenant_id == _TENANT


def test_build_threads_tenant_id_to_retrieve_memories(conn):
    with patch("chips.compiler.builder.retrieve_memories", return_value=[]) as mock_mem:
        BriefBuilder(conn, _make_embedder(), _make_compressor()).build(
            "fix auth", tenant_id=_TENANT
        )
    _, kwargs = mock_mem.call_args
    assert kwargs.get("tenant_id") == _TENANT


def test_build_threads_tenant_id_to_retrieve_diffs(conn):
    with patch("chips.compiler.builder.retrieve_diffs", return_value=[]) as mock_diffs:
        BriefBuilder(conn, _make_embedder(), _make_compressor()).build(
            "fix auth", tenant_id=_TENANT
        )
    _, kwargs = mock_diffs.call_args
    assert kwargs.get("tenant_id") == _TENANT


def test_build_threads_tenant_id_to_retrieve_file_signals(conn):
    with patch("chips.compiler.builder.retrieve_file_signals", return_value=[]) as mock_fs:
        BriefBuilder(conn, _make_embedder(), _make_compressor()).build(
            "fix auth", files=["src/auth.py"], tenant_id=_TENANT
        )
    _, kwargs = mock_fs.call_args
    assert kwargs.get("tenant_id") == _TENANT


def test_build_includes_related_tests_from_selected_files(conn):
    with patch(
        "chips.compiler.builder.retrieve_related_tests",
        return_value=["tests/test_auth.py"],
    ) as related_tests:
        brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build(
            "fix auth", files=["src/auth.py"], tenant_id=_TENANT
        )

    assert brief.retrieved.tests == ["tests/test_auth.py"]
    related_tests.assert_called_once_with(
        conn, ["src/auth.py"], tenant_id=_TENANT
    )


def test_build_marks_related_tests_not_provided_without_selected_files(conn):
    with patch("chips.compiler.builder.retrieve_related_tests") as related_tests:
        brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build("fix auth")

    assert brief.retrieved.tests == []
    assert brief.data_sources["related_tests"] == SourceStatus(
        status="not_provided",
        detail="no selected files for test association",
    )
    related_tests.assert_not_called()


def test_build_persists_tenant_id_to_db(conn):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor())
    brief = builder.build("fix crash", tenant_id=_TENANT)
    row = conn.execute(
        "SELECT tenant_id FROM cortex_briefs WHERE brief_id = %s",
        (str(brief.brief_id),),
    ).fetchone()
    assert row is not None
    assert str(row[0]) == _TENANT


def test_build_tenant_id_none_by_default(conn):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor())
    brief = builder.build("fix crash")
    assert brief.tenant_id is None


def test_build_raises_when_require_tenant_set_and_none_passed(conn, monkeypatch):
    monkeypatch.setenv("CHIPS_REQUIRE_TENANT_ID", "1")
    with pytest.raises(ValueError, match="CHIPS_REQUIRE_TENANT_ID"):
        BriefBuilder(conn, _make_embedder(), _make_compressor()).build("fix crash")


# ── L6: source probes are cached with a short TTL (avoid re-probing every build) ──


def test_build_probes_runtime_and_workflow_on_first_call(conn):
    with patch(
        "chips.compiler.builder.probe_runtime", return_value=SourceStatus(status="available")
    ) as mock_runtime, patch(
        "chips.compiler.builder.probe_workflow", return_value=SourceStatus(status="available")
    ) as mock_workflow:
        BriefBuilder(conn, _make_embedder(), _make_compressor()).build("fix auth")
    mock_runtime.assert_called_once()
    mock_workflow.assert_called_once()


def test_build_does_not_reprobe_within_ttl_window(conn):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor())
    with patch(
        "chips.compiler.builder.probe_runtime", return_value=SourceStatus(status="available")
    ) as mock_runtime, patch(
        "chips.compiler.builder.probe_workflow", return_value=SourceStatus(status="available")
    ) as mock_workflow:
        builder.build("fix auth")
        builder.build("fix auth again")
    mock_runtime.assert_called_once()
    mock_workflow.assert_called_once()


def test_build_reprobes_after_ttl_expires(conn, monkeypatch):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor())
    fake_now = [1000.0]
    monkeypatch.setattr(
        "chips.compiler.builder.time.monotonic", lambda: fake_now[0]
    )
    with patch(
        "chips.compiler.builder.probe_runtime", return_value=SourceStatus(status="available")
    ) as mock_runtime, patch(
        "chips.compiler.builder.probe_workflow", return_value=SourceStatus(status="available")
    ) as mock_workflow:
        builder.build("fix auth")
        fake_now[0] += 31.0  # past the 30s TTL
        builder.build("fix auth again")
    assert mock_runtime.call_count == 2
    assert mock_workflow.call_count == 2
