"""Bounded, read-only calibration of the Codex forward-measurement harness."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from chips.evaluation.codex_exec_runner import parse_codex_jsonl


_TASK = (
    "Read pyproject.toml in this worktree and compute its SHA-256 digest. "
    "Reply with only the lowercase 64-character hex digest. Do not edit files."
)
_BRIEF = json.dumps(
    {"kind": "synthetic_transport_calibration", "padding": "x" * 8000},
    sort_keys=True,
    separators=(",", ":"),
)


@dataclass(frozen=True, slots=True)
class CalibrationProcessOutput:
    stdout: str
    stderr: str
    returncode: int
    elapsed_seconds: float
    timed_out: bool = False


CalibrationRunner = Callable[[str, float], CalibrationProcessOutput]


def calibration_prompts() -> tuple[str, str]:
    """Return exact control and synthetic-brief prompts for transport testing."""
    return _TASK, f"{_TASK}\n\n<calibration-brief>\n{_BRIEF}\n</calibration-brief>"


def _assess_arm(
    name: str,
    prompt: str,
    output: CalibrationProcessOutput,
    expected_digest: str,
) -> dict[str, object]:
    events: list[dict[str, object]] = []
    malformed = 0
    for line in output.stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            malformed += 1
            continue
        if isinstance(event, dict):
            events.append(event)
        else:
            malformed += 1
    counts = Counter(str(event.get("type")) for event in events)
    answers = [
        str(item.get("text"))
        for event in events
        if event.get("type") == "item.completed"
        and isinstance((item := event.get("item")), dict)
        and item.get("type") == "agent_message"
    ]
    execution = parse_codex_jsonl(
        output.stdout,
        elapsed_seconds=output.elapsed_seconds,
        returncode=output.returncode,
    )
    gross = execution.input_tokens
    cached = execution.cached_tokens
    reasons: list[str] = []
    if output.timed_out:
        reasons.append("timeout")
    if output.returncode != 0:
        reasons.append("nonzero_exit")
    if malformed:
        reasons.append("malformed_jsonl")
    if counts["turn.completed"] != 1 or not execution.completed:
        reasons.append("missing_completed_turn")
    if gross is None or cached is None or execution.output_tokens is None:
        reasons.append("missing_usage")
    elif cached > gross:
        reasons.append("impossible_cache")
    if execution.tool_calls is None or execution.tool_calls < 1:
        reasons.append("missing_tool_event")
    if not answers or answers[-1].strip() != expected_digest:
        reasons.append("wrong_answer")
    return {
        "arm": name,
        "prompt_bytes": len(prompt.encode("utf-8")),
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "elapsed_seconds": output.elapsed_seconds,
        "returncode": output.returncode,
        "timed_out": output.timed_out,
        "completed": execution.completed,
        "gross_input_tokens": gross,
        "cached_input_tokens": cached,
        "uncached_input_tokens": gross - cached if gross is not None and cached is not None and cached <= gross else None,
        "output_tokens": execution.output_tokens,
        "tool_calls": execution.tool_calls,
        "event_counts": dict(sorted(counts.items())),
        "raw_jsonl_bytes": len(output.stdout.encode("utf-8")),
        "errors": reasons,
    }


def run_calibration(
    *,
    expected_digest: str,
    run_process: CalibrationRunner,
    timeout_seconds: float = 120.0,
) -> tuple[dict[str, object], dict[str, CalibrationProcessOutput]]:
    """Run at most two arms; stop immediately after an invalid first arm."""
    if timeout_seconds <= 0 or timeout_seconds > 120:
        raise ValueError("calibration arm timeout must be in (0, 120] seconds")
    if len(expected_digest) != 64 or any(c not in "0123456789abcdef" for c in expected_digest):
        raise ValueError("expected digest must be a lowercase SHA-256 hex value")
    baseline_prompt, treatment_prompt = calibration_prompts()
    if not treatment_prompt.startswith(baseline_prompt + "\n\n<calibration-brief>\n"):
        raise AssertionError("calibration treatment prompt differs outside the brief")
    results: list[dict[str, object]] = []
    raw: dict[str, CalibrationProcessOutput] = {}
    for name, prompt in (("baseline", baseline_prompt), ("synthetic_brief", treatment_prompt)):
        output = run_process(prompt, timeout_seconds)
        raw[name] = output
        result = _assess_arm(name, prompt, output, expected_digest)
        results.append(result)
        if result["errors"]:
            break
    passed = len(results) == 2 and not any(result["errors"] for result in results)
    report: dict[str, object] = {
        "schema_version": 1,
        "purpose": "transport_and_measurement_calibration_only",
        "status": "passed" if passed else "stopped",
        "expected_digest": expected_digest,
        "arm_timeout_seconds": timeout_seconds,
        "early_stop_rule": "stop on timeout, nonzero exit, malformed or missing final JSONL/usage, missing tool event, or incorrect answer",
        "arms": results,
        "skipped_arms": ["synthetic_brief"] if len(results) == 1 else [],
    }
    return report, raw
