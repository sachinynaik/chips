from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest

from chips.compiler.agent_brief import context_brief_to_agent_projection
from chips.compiler.brief_snapshot import context_brief_to_snapshot
from chips.compiler.models import ContextBrief, EvidenceBundle, RetrievedItems
from chips.evaluation.codex_exec_runner import parse_codex_jsonl
from chips.evaluation.forward_trace_audit import (
    audit_forward_pilot,
    render_forward_audit_markdown,
)


_TASK = "Add the checkpoint projection."
_BASELINE_PROMPT = _TASK + "\n\n<evaluation-environment>same</evaluation-environment>"
_BRIEF_ID = UUID(int=1)
_BRIEF_ARTIFACT_ID = f"forward-brief:{_BRIEF_ID}"
_BRIEF = ContextBrief(
    brief_id=_BRIEF_ID,
    task=_TASK,
    scope="evaluation",
    generated_at=datetime(2026, 1, 1, tzinfo=UTC),
    latency_ms=1,
    task_kind="feature",
    retrieved=RetrievedItems(),
    ranked_signals=[],
    hard_constraints=[],
    compressed_context="Evidence context",
    evidence_bundle=EvidenceBundle(bundle_id=_BRIEF_ID, evidence=[]),
)
_CHIPS_PROMPT = (
    _BASELINE_PROMPT
    + "\n\n<chips-brief>\n"
    + json.dumps(
        context_brief_to_agent_projection(_BRIEF),
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    + "\n</chips-brief>"
)


def _fixtures() -> tuple[dict, dict[str, dict]]:
    manifest = {
        "task": {"task_id": "checkpoint", "task_text": _TASK},
        "brief_artifact_id": _BRIEF_ARTIFACT_ID,
        "runs": [],
    }
    traces: dict[str, dict[str, Any]] = {}
    for pair, order in enumerate(
        (("baseline", "chips"), ("chips", "baseline")), start=1
    ):
        run: dict[str, Any] = {"arm_order": list(order)}
        for arm in ("baseline", "chips"):
            trace_id = f"forward-agent-trace:{pair}-{arm}"
            raw_jsonl = "\n".join(
                (
                    '{"type":"item.completed","item":{"type":"command_execution","exit_code":0}}',
                    '{"type":"item.completed","item":{"type":"web_search","status":"completed"}}',
                    '{"type":"turn.completed","usage":{"input_tokens":100,"cached_input_tokens":80,"output_tokens":9}}',
                )
            )
            execution = parse_codex_jsonl(raw_jsonl, elapsed_seconds=float(pair))
            metrics = {
                "tool_calls": execution.tool_calls,
                "elapsed_seconds": execution.elapsed_seconds,
                "completed": execution.completed,
                "input_tokens": execution.input_tokens,
                "output_tokens": execution.output_tokens,
                "cached_tokens": execution.cached_tokens,
                "tool_errors": execution.tool_errors,
                "repair_loops": execution.repair_loops,
            }
            run[arm] = {
                "arm": arm,
                "accepted": True,
                "execution": {**metrics, "trace_artifact_id": trace_id},
            }
            traces[trace_id] = {
                "task_id": "checkpoint",
                "arm": arm,
                "brief_artifact_id": f"brief:{_BRIEF_ID}" if arm == "chips" else None,
                "prompt": _CHIPS_PROMPT if arm == "chips" else _BASELINE_PROMPT,
                "raw_jsonl": raw_jsonl,
                "returncode": 0,
                "execution": metrics,
            }
        manifest["runs"].append(run)
    return manifest, traces


def test_audit_checks_all_four_traces_and_separates_cached_tokens() -> None:
    manifest, traces = _fixtures()

    audit = audit_forward_pilot(
        manifest,
        resolve_trace=traces.get,
        resolve_brief={_BRIEF_ARTIFACT_ID: context_brief_to_snapshot(_BRIEF)}.get,
    )

    assert len(audit["rows"]) == 4
    assert all(row["uncached_input_tokens"] == 20 for row in audit["rows"])
    assert all(row["legacy_counted_calls"] == 1 for row in audit["rows"])
    assert all(
        row["event_counts"]["item.completed:web_search"] == 1 for row in audit["rows"]
    )
    rendered = render_forward_audit_markdown(audit)
    assert (
        "Counted calls are completed command, function, and MCP events only" in rendered
    )
    assert "forward-agent-trace:2-chips" in rendered


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("missing_trace", "trace artifact is unavailable"),
        ("missing_brief", "persisted treatment brief is unavailable"),
        ("input_mismatch", "inconsistent input_tokens"),
        ("brief_leak", "incorrect brief provenance"),
        ("prompt_drift", "prompts differ between repeated runs"),
        ("extra_treatment_instruction", "treatment prompt differs beyond"),
        ("altered_brief", "treatment prompt differs beyond"),
        ("invalid_jsonl", "invalid JSONL"),
        ("duplicate_turn", "requires one completed turn"),
        ("impossible_cache", "impossible cached token usage"),
    ],
)
def test_audit_fails_closed_on_broken_provenance_or_measurement(
    mutation: str, message: str
) -> None:
    manifest, traces = _fixtures()
    briefs = {_BRIEF_ARTIFACT_ID: context_brief_to_snapshot(_BRIEF)}
    trace_id = "forward-agent-trace:2-chips"
    if mutation == "missing_trace":
        del traces[trace_id]
    elif mutation == "missing_brief":
        briefs.clear()
    elif mutation == "input_mismatch":
        manifest["runs"][1]["chips"]["execution"]["input_tokens"] = 101
    elif mutation == "brief_leak":
        traces["forward-agent-trace:1-baseline"]["brief_artifact_id"] = (
            f"brief:{_BRIEF_ID}"
        )
    elif mutation == "prompt_drift":
        traces[trace_id]["prompt"] = _CHIPS_PROMPT + " DRIFT"
    elif mutation == "extra_treatment_instruction":
        for pair in (1, 2):
            traces[f"forward-agent-trace:{pair}-chips"]["prompt"] = (
                _BASELINE_PROMPT
                + "\n\nEXTRA INSTRUCTION"
                + _CHIPS_PROMPT.removeprefix(_BASELINE_PROMPT)
            )
    elif mutation == "altered_brief":
        for pair in (1, 2):
            traces[f"forward-agent-trace:{pair}-chips"]["prompt"] = (
                _CHIPS_PROMPT.replace('"task_kind":"feature"', '"task_kind":"bugfix"')
            )
    elif mutation == "invalid_jsonl":
        traces[trace_id]["raw_jsonl"] += "\nnot-json"
    elif mutation == "duplicate_turn":
        traces[trace_id]["raw_jsonl"] += (
            '\n{"type":"turn.completed","usage":{"input_tokens":100,'
            '"cached_input_tokens":80,"output_tokens":9}}'
        )
    elif mutation == "impossible_cache":
        traces[trace_id]["raw_jsonl"] = traces[trace_id]["raw_jsonl"].replace(
            '"cached_input_tokens":80', '"cached_input_tokens":101'
        )
        traces[trace_id]["execution"]["cached_tokens"] = 101
        manifest["runs"][1]["chips"]["execution"]["cached_tokens"] = 101

    with pytest.raises(ValueError, match=message):
        audit_forward_pilot(
            deepcopy(manifest), resolve_trace=traces.get, resolve_brief=briefs.get
        )
