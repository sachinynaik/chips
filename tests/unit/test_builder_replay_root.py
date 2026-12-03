from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from chips.compiler.builder import BriefBuilder, _Retrieval
from chips.compiler.file_selection import FileSelection, FileSelectionOrigin, SelectedFile
from chips.compiler.models import SourceStatus
from chips.harvester.repository_scope import RepositoryScope


def test_retrieve_passes_replay_root_to_structural_retrieval(tmp_path):
    builder = object.__new__(BriefBuilder)
    builder._conn = MagicMock()
    governor = SimpleNamespace(triggered=False, reason="", skipped_sources=[], mean_confidence=0.0, item_count=0)

    with (
        patch("chips.compiler.builder.BriefLearningService") as learning_service,
        patch("chips.compiler.builder.retrieve_memories", return_value=[]),
        patch("chips.compiler.builder.governor_evaluate", return_value=governor),
        patch("chips.compiler.builder.retrieve_file_signals", return_value=[]),
        patch("chips.compiler.builder.retrieve_diffs", return_value=[]),
        patch(
            "chips.compiler.builder.retrieve_structural",
            # Real structural items carry their defined name in item_id (F4).
            return_value=[{
                "item_id": "struct:src/chips/mcp/tools/health.py:get_harvester_health",
                "text": "def get_harvester_health():",
            }],
        ) as structural,
    ):
        learning_service.return_value.load_adjustments.return_value = {}
        builder._retrieve(
            [0.1],
            scope=None,
            files=["src/auth.py"],
            tenant_id=None,
            repo_root=tmp_path,
        )

    structural.assert_called_once_with(["src/auth.py"], base_path=tmp_path)


def test_retrieve_uses_historical_memory_candidates_when_callers_omit_files():
    builder = object.__new__(BriefBuilder)
    builder._conn = MagicMock()
    governor = SimpleNamespace(triggered=False, reason="", skipped_sources=[], mean_confidence=0.0, item_count=0)

    with (
        patch("chips.compiler.builder.BriefLearningService") as learning_service,
        patch(
            "chips.compiler.builder.retrieve_memories",
            return_value=[{"source": "historic-commit", "content": "auth regression"}],
        ),
        patch(
            "chips.compiler.builder.candidate_file_paths_from_memories",
            return_value=["src/auth.py"],
        ) as candidates,
        patch("chips.compiler.builder.governor_evaluate", return_value=governor),
        patch("chips.compiler.builder.retrieve_file_signals", return_value=[]) as file_signals,
        patch("chips.compiler.builder.retrieve_diffs", return_value=[]),
        patch("chips.compiler.builder.retrieve_structural", return_value=[]),
    ):
        learning_service.return_value.load_adjustments.return_value = {}
        builder._retrieve([0.1], scope=None, files=None, tenant_id=None)

    candidates.assert_called_once()
    assert file_signals.call_args.args[1] == ["src/auth.py"]


def test_retrieve_uses_scoped_typed_selection_when_callers_omit_files():
    builder = object.__new__(BriefBuilder)
    builder._conn = MagicMock()
    builder._repository_scope = RepositoryScope.from_values(
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        tenant_id="tenant-a",
    )
    governor = SimpleNamespace(triggered=False, reason="", skipped_sources=[], mean_confidence=0.0, item_count=0)
    selection = FileSelection(
        origin=FileSelectionOrigin.INFERRED,
        repository_id=builder._repository_scope.repository_id,
        candidate_limit=30,
        items=(SelectedFile(path="src/auth.py", source_commit_ids=("historic-commit",)),),
    )

    with (
        patch("chips.compiler.builder.BriefLearningService") as learning_service,
        patch("chips.compiler.builder.retrieve_memories", return_value=[{"source": "historic-commit"}]),
        patch("chips.compiler.builder.candidate_file_selection_from_memories", return_value=selection) as candidates,
        patch("chips.compiler.builder.governor_evaluate", return_value=governor),
        patch("chips.compiler.builder.retrieve_file_signals", return_value=[]) as file_signals,
        patch("chips.compiler.builder.retrieve_diffs", return_value=[]),
        patch("chips.compiler.builder.retrieve_structural", return_value=[]),
    ):
        learning_service.return_value.load_adjustments.return_value = {}
        retrieval = builder._retrieve([0.1], scope=None, files=None, tenant_id="tenant-a")

    candidates.assert_called_once()
    assert candidates.call_args.args[0] is builder._conn
    assert candidates.call_args.args[1][0]["source"] == "historic-commit"
    assert candidates.call_args.kwargs["repository_scope"] == builder._repository_scope
    assert file_signals.call_args.args[1] == ["src/auth.py"]
    assert retrieval.file_selection == selection


def test_retrieve_rejects_unsafe_explicit_files_before_downstream_retrieval():
    builder = object.__new__(BriefBuilder)
    builder._conn = MagicMock()
    governor = SimpleNamespace(triggered=False, reason="", skipped_sources=[], mean_confidence=0.0, item_count=0)

    with (
        patch("chips.compiler.builder.BriefLearningService") as learning_service,
        patch("chips.compiler.builder.retrieve_memories", return_value=[]),
        patch("chips.compiler.builder.governor_evaluate", return_value=governor),
        patch("chips.compiler.builder.retrieve_file_signals") as file_signals,
        patch("chips.compiler.builder.retrieve_diffs"),
    ):
        learning_service.return_value.load_adjustments.return_value = {}
        with pytest.raises(ValueError, match="invalid explicit repository path"):
            builder._retrieve([0.1], scope=None, files=["../secret"], tenant_id=None)

    file_signals.assert_not_called()


def test_retrieve_surfaces_rejected_inferred_candidates_as_unavailable():
    builder = object.__new__(BriefBuilder)
    builder._conn = MagicMock()
    builder._repository_scope = RepositoryScope.from_values(
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        tenant_id=None,
    )
    governor = SimpleNamespace(triggered=False, reason="", skipped_sources=[], mean_confidence=0.0, item_count=0)
    selection = FileSelection(
        origin=FileSelectionOrigin.INFERRED,
        repository_id=builder._repository_scope.repository_id,
        candidate_limit=30,
        items=(),
        rejected_candidate_count=3,
    )

    with (
        patch("chips.compiler.builder.BriefLearningService") as learning_service,
        patch("chips.compiler.builder.retrieve_memories", return_value=[{"source": "bad-commit"}]),
        patch("chips.compiler.builder.candidate_file_selection_from_memories", return_value=selection),
        patch("chips.compiler.builder.governor_evaluate", return_value=governor),
        patch("chips.compiler.builder.retrieve_file_signals", return_value=[]),
        patch("chips.compiler.builder.retrieve_diffs", return_value=[]),
        patch("chips.compiler.builder.retrieve_structural", return_value=[]),
    ):
        learning_service.return_value.load_adjustments.return_value = {}
        retrieval = builder._retrieve([0.1], scope=None, files=None, tenant_id=None)

    assert retrieval.file_signals_status.status == "unavailable"
    assert retrieval.file_signals_status.detail == "3 inferred candidate paths rejected as unsafe"


def test_triggered_governor_retains_file_and_test_evidence_for_memory_candidates(tmp_path):
    builder = object.__new__(BriefBuilder)
    builder._conn = MagicMock()
    governor = SimpleNamespace(
        triggered=True,
        reason="high-confidence memory",
        skipped_sources=["diffs", "file_signals"],
        mean_confidence=0.9,
        item_count=1,
    )
    structural_items = [{"item_id": "struct:src/auth.py#authenticate"}]

    with (
        patch("chips.compiler.builder.BriefLearningService") as learning_service,
        patch("chips.compiler.builder.retrieve_memories", return_value=[{"id": "memory-1"}]),
        patch(
            "chips.compiler.builder.candidate_file_paths_from_memories",
            return_value=["src/auth.py"],
        ) as candidates,
        patch("chips.compiler.builder.governor_evaluate", return_value=governor),
        patch("chips.compiler.builder.retrieve_file_signals", return_value=[]) as file_signals,
        patch(
            "chips.compiler.builder.retrieve_related_tests",
            return_value=["tests/test_auth.py"],
        ) as related_tests,
        patch("chips.compiler.builder.retrieve_diffs") as diffs,
        patch(
            "chips.compiler.builder.retrieve_structural", return_value=structural_items
        ) as structural,
    ):
        learning_service.return_value.load_adjustments.return_value = {}
        result = builder._retrieve(
            [0.1], scope=None, files=None, tenant_id=None, repo_root=tmp_path
        )

    candidates.assert_called_once()
    structural.assert_called_once_with(["src/auth.py"], base_path=tmp_path)
    file_signals.assert_called_once_with(builder._conn, ["src/auth.py"], tenant_id=None)
    related_tests.assert_called_once_with(builder._conn, ["src/auth.py"], tenant_id=None)
    diffs.assert_not_called()
    assert result.structural_items == structural_items
    assert result.related_tests == ["tests/test_auth.py"]


def test_triggered_governor_reenables_secondary_sources_when_task_anchors_are_uncovered(
    tmp_path,
):
    from chips.compiler.task_anchors import TaskAnchorResolution

    builder = object.__new__(BriefBuilder)
    builder._conn = MagicMock()
    governor = SimpleNamespace(
        triggered=True,
        reason="high-confidence memory",
        skipped_sources=["diffs", "file_signals"],
        mean_confidence=0.9,
        item_count=1,
    )
    anchors = TaskAnchorResolution(
        paths=("src/chips/mcp/tools/health.py",),
        symbol_names=("get_harvester_health",),
    )

    with (
        patch("chips.compiler.builder.BriefLearningService") as learning_service,
        patch("chips.compiler.builder.retrieve_memories", return_value=[{"id": "memory-1"}]),
        patch(
            "chips.compiler.builder.candidate_file_paths_from_memories",
            return_value=["src/chips/harvester/daemon.py"],
        ),
        patch("chips.compiler.builder.resolve_task_anchor_files", return_value=anchors),
        patch("chips.compiler.builder.governor_evaluate", return_value=governor),
        patch("chips.compiler.builder.retrieve_file_signals", return_value=[]) as file_signals,
        patch("chips.compiler.builder.retrieve_diffs", return_value=[]) as diffs,
        patch("chips.compiler.builder.retrieve_structural", return_value=[]),
    ):
        learning_service.return_value.load_adjustments.return_value = {}
        result = builder._retrieve(
            [0.1],
            scope=None,
            files=None,
            tenant_id=None,
            repo_root=tmp_path,
            task="Expose get_harvester_health replay details.",
        )

    assert result.governor.triggered is False
    assert "lack lossless structural coverage" in result.governor.reason
    file_signals.assert_called_once()
    diffs.assert_called_once()


def test_triggered_governor_uses_current_working_directory_for_task_anchors(
    tmp_path,
    monkeypatch,
):
    from chips.compiler.task_anchors import TaskAnchorResolution

    monkeypatch.chdir(tmp_path)
    builder = object.__new__(BriefBuilder)
    builder._conn = MagicMock()
    governor = SimpleNamespace(
        triggered=True,
        reason="high-confidence memory",
        skipped_sources=["diffs", "file_signals"],
        mean_confidence=0.9,
        item_count=1,
    )
    anchors = TaskAnchorResolution(paths=(), symbol_names=())

    with (
        patch("chips.compiler.builder.BriefLearningService") as learning_service,
        patch("chips.compiler.builder.retrieve_memories", return_value=[{"id": "memory-1"}]),
        patch("chips.compiler.builder.candidate_file_paths_from_memories", return_value=[]),
        patch("chips.compiler.builder.resolve_task_anchor_files", return_value=anchors) as resolve,
        patch("chips.compiler.builder.governor_evaluate", return_value=governor),
        patch("chips.compiler.builder.retrieve_structural", return_value=[]),
    ):
        learning_service.return_value.load_adjustments.return_value = {}
        builder._retrieve(
            [0.1],
            scope=None,
            files=None,
            tenant_id=None,
            task="Expose get_harvester_health replay details.",
        )

    resolve.assert_called_once_with(
        "Expose get_harvester_health replay details.", repo_root=tmp_path
    )


def test_triggered_governor_augments_structural_retrieval_with_task_anchor_files(tmp_path):
    from chips.compiler.task_anchors import TaskAnchorResolution

    builder = object.__new__(BriefBuilder)
    builder._conn = MagicMock()
    governor = SimpleNamespace(
        triggered=True,
        reason="high-confidence memory",
        skipped_sources=["diffs", "file_signals"],
        mean_confidence=0.9,
        item_count=1,
    )
    anchors = TaskAnchorResolution(
        paths=("src/chips/mcp/tools/health.py",),
        symbol_names=("get_harvester_health",),
    )

    with (
        patch("chips.compiler.builder.BriefLearningService") as learning_service,
        patch("chips.compiler.builder.retrieve_memories", return_value=[{"id": "memory-1"}]),
        patch(
            "chips.compiler.builder.candidate_file_paths_from_memories",
            return_value=["src/chips/harvester/daemon.py"],
        ),
        patch("chips.compiler.builder.resolve_task_anchor_files", return_value=anchors),
        patch("chips.compiler.builder.governor_evaluate", return_value=governor),
        patch("chips.compiler.builder.retrieve_file_signals", return_value=[]) as file_signals,
        patch("chips.compiler.builder.retrieve_related_tests", return_value=[]) as related_tests,
        patch("chips.compiler.builder.retrieve_diffs") as diffs,
        patch(
            "chips.compiler.builder.retrieve_structural",
            # Real structural items carry their defined name in item_id (F4).
            return_value=[{
                "item_id": "struct:src/chips/mcp/tools/health.py:get_harvester_health",
                "text": "def get_harvester_health():",
            }],
        ) as structural,
    ):
        learning_service.return_value.load_adjustments.return_value = {}
        builder._retrieve(
            [0.1],
            scope=None,
            files=None,
            tenant_id=None,
            repo_root=tmp_path,
            task="Expose get_harvester_health replay details.",
        )

    structural.assert_called_once_with(
        ["src/chips/harvester/daemon.py", "src/chips/mcp/tools/health.py"],
        anchor_names=["get_harvester_health"],
        base_path=tmp_path,
    )
    file_signals.assert_called_once_with(
        builder._conn,
        ["src/chips/harvester/daemon.py", "src/chips/mcp/tools/health.py"],
        tenant_id=None,
    )
    related_tests.assert_called_once_with(
        builder._conn,
        ["src/chips/harvester/daemon.py", "src/chips/mcp/tools/health.py"],
        tenant_id=None,
    )
    diffs.assert_not_called()


def test_replay_assembly_disables_live_runtime_and_workflow_probes():
    builder = object.__new__(BriefBuilder)
    builder._conn = MagicMock()
    builder._policy_loader = None
    retrieval = _Retrieval(
        memories=[],
        file_signals=[],
        file_signals_status=SourceStatus(status="not_configured"),
        diffs=[],
        structural_items=[],
        governor=SimpleNamespace(),
    )

    with (
        patch("chips.compiler.builder.probe_runtime") as runtime_probe,
        patch("chips.compiler.builder.probe_workflow") as workflow_probe,
        patch("chips.compiler.builder.rank_signals", return_value=[]),
        patch("chips.compiler.builder.ConstraintRepository") as constraints,
    ):
        constraints.return_value.for_scope.return_value = []
        assembly = builder._rank_and_assemble(
            scope=None,
            tenant_id=None,
            retrieval=retrieval,
            allow_live_probes=False,
        )

    runtime_probe.assert_not_called()
    workflow_probe.assert_not_called()
    assert assembly.runtime_status.status == "not_configured"
    assert assembly.workflow_status.status == "not_configured"
