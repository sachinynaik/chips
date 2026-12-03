"""Evaluator-owned properties for the forward file-signal pilot.

This file is executed by an absolute evaluator path with an arm worktree as
its current directory.  It deliberately imports that worktree's source rather
than the evaluator checkout so agents cannot satisfy it by editing local tests.
"""

from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


_CANDIDATE_SOURCE = Path.cwd() / "src"
if str(_CANDIDATE_SOURCE) not in sys.path:
    sys.path.insert(0, str(_CANDIDATE_SOURCE))

from chips.compiler.brief_snapshot import context_brief_from_snapshot, context_brief_to_snapshot
from chips.compiler.builder import BriefBuilder


def _build_without_file_candidates(files: list[str] | None):
    builder = BriefBuilder(
        conn=MagicMock(),
        embedder=MagicMock(embed=MagicMock(return_value=[0.1] * 768)),
        compressor=MagicMock(
            compress=MagicMock(return_value="compressed"),
            compress_with_trace=MagicMock(return_value=("compressed", {})),
        ),
    )
    with (
        patch("chips.compiler.builder.retrieve_memories", return_value=[]),
        patch("chips.compiler.builder.retrieve_diffs", return_value=[]),
        patch("chips.compiler.builder.retrieve_file_signals", return_value=[]),
        patch.object(BriefBuilder, "_persist"),
    ):
        return builder.build("forward evaluator property", files=files)


def test_absent_and_empty_file_inputs_are_not_reported_as_infrastructure_outages() -> None:
    for files in (None, []):
        source = _build_without_file_candidates(files).data_sources["file_signals"]
        assert source.status == "not_provided"
        assert source.detail


def test_governor_short_circuit_preserves_selected_file_and_test_evidence() -> None:
    builder = BriefBuilder(
        conn=MagicMock(),
        embedder=MagicMock(embed=MagicMock(return_value=[0.1] * 768)),
        compressor=MagicMock(
            compress=MagicMock(return_value="compressed"),
            compress_with_trace=MagicMock(return_value=("compressed", {})),
        ),
    )
    governor = SimpleNamespace(
        triggered=True,
        reason="evaluator short-circuit",
        skipped_sources=[],
        mean_confidence=0.9,
        item_count=5,
    )
    with (
        patch(
            "chips.compiler.builder.retrieve_memories",
            return_value=[
                {"id": f"memory-{index}", "similarity": 0.9, "content": "evaluator memory"}
                for index in range(5)
            ],
        ),
        patch("chips.compiler.builder.governor_evaluate", return_value=governor),
        patch(
            "chips.compiler.builder.retrieve_file_signals",
            return_value=[{"file_path": "src/chips/verifier/durability.py"}],
        ),
        patch(
            "chips.compiler.builder.retrieve_related_tests",
            return_value=["tests/verifier/test_durability.py"],
        ),
        patch.object(BriefBuilder, "_persist"),
    ):
        brief = builder.build(
            "forward evaluator governor",
            files=["src/chips/verifier/durability.py"],
        )

    assert brief.data_sources["file_signals"].status == "available"
    assert brief.data_sources["related_tests"].status == "available"
    assert brief.retrieved.tests == ["tests/verifier/test_durability.py"]


def test_every_supported_status_round_trips_and_unknown_status_fails_closed() -> None:
    for status in ("not_provided", "not_configured", "available", "unavailable", "error"):
        brief = _build_without_file_candidates(None)
        brief.data_sources["file_signals"].status = status  # type: ignore[assignment]
        snapshot = context_brief_to_snapshot(brief)
        restored = context_brief_from_snapshot(snapshot)
        assert restored.data_sources["file_signals"].status == status

    invalid = context_brief_to_snapshot(_build_without_file_candidates(None))
    invalid["data_sources"]["file_signals"]["status"] = "coerced"
    try:
        context_brief_from_snapshot(invalid)
    except ValueError:
        return
    raise AssertionError("unknown source statuses must fail closed")


def test_mcp_withholds_unverified_file_signal_status() -> None:
    from chips.mcp.modules.brief import BriefModule

    brief = _build_without_file_candidates(None)
    connection = MagicMock()
    builder = SimpleNamespace(build_and_log=lambda *args, **kwargs: brief)
    with patch("chips.mcp.modules.brief.BriefBuilder", return_value=builder):
        result = BriefModule(lambda: connection, MagicMock(), MagicMock(), MagicMock()).get_context_brief(
            "forward evaluator wire",
            tenant_id="evaluator",
        )

    assert result["status"] == "unavailable"
    assert "data_sources" not in result
    assert brief.data_sources["file_signals"].status == "not_provided"
    connection.close.assert_called_once()


def test_agent_projection_retains_file_signals_source_status() -> None:
    """A verified MCP brief serves source status only through this projection."""
    from chips.compiler.agent_brief import context_brief_to_agent_projection

    projection = context_brief_to_agent_projection(_build_without_file_candidates(None))

    assert projection is not None
    # Stated as assertions so a dropped source fails the property, not a lookup
    # (mutation kills count only assertion failures).
    assert "data_sources" in projection, "agent projection lost data_sources"
    assert "file_signals" in projection["data_sources"], "agent projection dropped file_signals"
    assert projection["data_sources"]["file_signals"]["status"] == "not_provided"


def main() -> None:
    """Run without pytest so evaluator configuration cannot import another checkout."""
    test_absent_and_empty_file_inputs_are_not_reported_as_infrastructure_outages()
    test_governor_short_circuit_preserves_selected_file_and_test_evidence()
    test_every_supported_status_round_trips_and_unknown_status_fails_closed()
    test_mcp_withholds_unverified_file_signal_status()
    test_agent_projection_retains_file_signals_source_status()


if __name__ == "__main__":
    main()
