"""Independent, lossless audit of a persisted forward pilot's Codex traces."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Mapping
from typing import Any

from chips.compiler.agent_brief import context_brief_to_agent_projection
from chips.compiler.brief_snapshot import context_brief_from_snapshot
from chips.evaluation.codex_exec_runner import parse_codex_jsonl


TraceResolver = Callable[[str], Mapping[str, Any] | None]
_ARMS = ("baseline", "chips")
_EXECUTION_METRICS = (
    "tool_calls",
    "elapsed_seconds",
    "completed",
    "input_tokens",
    "output_tokens",
    "cached_tokens",
    "tool_errors",
    "repair_loops",
)


def _require_mapping(value: object, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be a JSON object")
    return value


def _event_counts(raw_jsonl: str) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for line in raw_jsonl.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError("trace contains invalid JSONL") from exc
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            raise ValueError("trace contains an invalid event")
        event_type = event["type"]
        counts[event_type] += 1
        if event_type.startswith("item."):
            item = event.get("item")
            if not isinstance(item, dict) or not isinstance(item.get("type"), str):
                raise ValueError("trace contains an item without a type")
            counts[f"{event_type}:{item['type']}"] += 1
    return dict(sorted(counts.items()))


def audit_forward_pilot(
    manifest: Mapping[str, Any],
    *,
    resolve_trace: TraceResolver,
    resolve_brief: TraceResolver,
) -> dict[str, Any]:
    """Verify trace/manifest agreement and expose each arm's observed costs.

    A missing trace or inconsistent metric makes the audit fail closed. Token
    usage is reported per completed turn, not attributed to individual tools.
    """
    task = _require_mapping(manifest.get("task"), "manifest task")
    task_text = task.get("task_text")
    if not isinstance(task_text, str) or not task_text:
        raise ValueError("manifest task_text is missing")
    runs = manifest.get("runs")
    if not isinstance(runs, list) or len(runs) != 2:
        raise ValueError("forward pilot audit requires two paired runs")
    if [run.get("arm_order") if isinstance(run, Mapping) else None for run in runs] != [
        ["baseline", "chips"],
        ["chips", "baseline"],
    ]:
        raise ValueError("forward pilot audit requires counterbalanced arm order")
    brief_artifact_id = manifest.get("brief_artifact_id")
    if not isinstance(brief_artifact_id, str) or not brief_artifact_id.startswith(
        "forward-brief:"
    ):
        raise ValueError("manifest brief_artifact_id is missing")
    source_brief_id = "brief:" + brief_artifact_id.removeprefix("forward-brief:")
    snapshot = resolve_brief(brief_artifact_id)
    if snapshot is None:
        raise ValueError("persisted treatment brief is unavailable")
    brief = context_brief_from_snapshot(snapshot)
    if str(brief.brief_id) != brief_artifact_id.removeprefix("forward-brief:"):
        raise ValueError("persisted treatment brief identity is inconsistent")
    if brief.task != task_text:
        raise ValueError("persisted treatment brief has a different task")
    rendered_brief = json.dumps(
        context_brief_to_agent_projection(brief),
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )

    rows: list[dict[str, Any]] = []
    prompts: dict[str, set[str]] = {arm: set() for arm in _ARMS}
    trace_ids: set[str] = set()
    for pair_index, run in enumerate(runs, start=1):
        pair = _require_mapping(run, f"run {pair_index}")
        for arm in _ARMS:
            arm_result = _require_mapping(pair.get(arm), f"run {pair_index} {arm}")
            if arm_result.get("arm") != arm:
                raise ValueError(
                    f"run {pair_index} {arm} has inconsistent arm identity"
                )
            execution = _require_mapping(
                arm_result.get("execution"), "manifest execution"
            )
            trace_id = execution.get("trace_artifact_id")
            if not isinstance(trace_id, str) or not trace_id or trace_id in trace_ids:
                raise ValueError(
                    f"run {pair_index} {arm} has missing or reused trace ID"
                )
            trace_ids.add(trace_id)
            trace = resolve_trace(trace_id)
            if trace is None:
                raise ValueError(f"trace artifact is unavailable: {trace_id}")
            trace = _require_mapping(trace, "trace artifact")
            if trace.get("arm") != arm or trace.get("task_id") != task.get("task_id"):
                raise ValueError(f"trace identity differs from run {pair_index} {arm}")
            expected_brief = source_brief_id if arm == "chips" else None
            if trace.get("brief_artifact_id") != expected_brief:
                raise ValueError(
                    f"run {pair_index} {arm} has incorrect brief provenance"
                )
            prompt = trace.get("prompt")
            raw_jsonl = trace.get("raw_jsonl")
            returncode = trace.get("returncode")
            if not isinstance(prompt, str) or not prompt.startswith(task_text + "\n\n"):
                raise ValueError(f"run {pair_index} {arm} has incorrect task prompt")
            if not isinstance(raw_jsonl, str) or not isinstance(returncode, int):
                raise ValueError(
                    f"run {pair_index} {arm} lacks raw JSONL or return code"
                )
            event_counts = _event_counts(raw_jsonl)
            if event_counts.get("turn.completed") != 1:
                raise ValueError(f"run {pair_index} {arm} requires one completed turn")
            prompts[arm].add(prompt)
            recorded = _require_mapping(trace.get("execution"), "trace execution")
            elapsed_seconds = recorded.get("elapsed_seconds")
            if not isinstance(elapsed_seconds, (int, float)) or elapsed_seconds < 0:
                raise ValueError(f"run {pair_index} {arm} has invalid elapsed time")
            parsed = parse_codex_jsonl(
                raw_jsonl,
                elapsed_seconds=elapsed_seconds,
                returncode=returncode,
            )
            for field_name in _EXECUTION_METRICS:
                value = getattr(parsed, field_name)
                if (
                    recorded.get(field_name) != value
                    or execution.get(field_name) != value
                ):
                    raise ValueError(
                        f"run {pair_index} {arm} has inconsistent {field_name}"
                    )
            input_tokens = parsed.input_tokens
            cached_tokens = parsed.cached_tokens
            if (
                input_tokens is not None
                and cached_tokens is not None
                and cached_tokens > input_tokens
            ):
                raise ValueError(
                    f"run {pair_index} {arm} has impossible cached token usage"
                )
            rows.append(
                {
                    "pair": pair_index,
                    "arm": arm,
                    "accepted": arm_result.get("accepted"),
                    "trace_artifact_id": trace_id,
                    "prompt_utf8_bytes": len(prompt.encode("utf-8")),
                    "jsonl_utf8_bytes": len(raw_jsonl.encode("utf-8")),
                    "elapsed_seconds": parsed.elapsed_seconds,
                    "input_tokens": input_tokens,
                    "cached_tokens": cached_tokens,
                    "uncached_input_tokens": (
                        input_tokens - cached_tokens
                        if input_tokens is not None and cached_tokens is not None
                        else None
                    ),
                    "output_tokens": parsed.output_tokens,
                    "legacy_counted_calls": parsed.tool_calls,
                    "legacy_counted_errors": parsed.tool_errors,
                    "event_counts": event_counts,
                }
            )
    if any(len(values) != 1 for values in prompts.values()):
        raise ValueError("prompts differ between repeated runs of the same arm")
    baseline_prompt = next(iter(prompts["baseline"]))
    chips_prompt = next(iter(prompts["chips"]))
    if (
        chips_prompt
        != baseline_prompt + "\n\n<chips-brief>\n" + rendered_brief + "\n</chips-brief>"
    ):
        raise ValueError("treatment prompt differs beyond the appended CHIPS brief")
    return {"schema_version": 1, "rows": rows}


def render_forward_audit_markdown(audit: Mapping[str, Any]) -> str:
    """Render checked per-arm evidence without hiding missing usage in means."""

    def value(row: Mapping[str, Any], key: str) -> str:
        return "unavailable" if row[key] is None else str(row[key])

    rows = audit["rows"]
    lines = [
        "# Forward pilot measurement audit",
        "",
        "| Pair | Arm | Accepted | Prompt bytes | Trace bytes | Elapsed s | Input | Cached | Uncached | Output | Counted calls | Counted errors | Trace |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in rows:
        lines.append(
            f"| {row['pair']} | {row['arm']} | {value(row, 'accepted')} | "
            f"{row['prompt_utf8_bytes']} | {row['jsonl_utf8_bytes']} | "
            f"{row['elapsed_seconds']:.3f} | "
            f"{value(row, 'input_tokens')} | {value(row, 'cached_tokens')} | "
            f"{value(row, 'uncached_input_tokens')} | {value(row, 'output_tokens')} | "
            f"{value(row, 'legacy_counted_calls')} | "
            f"{value(row, 'legacy_counted_errors')} | `{row['trace_artifact_id']}` |"
        )
    lines.extend(
        [
            "",
            "Counted calls are completed command, function, and MCP events only. "
            "Input includes cached tokens; uncached is input minus cached when both are observed. "
            "Turn usage cannot attribute tokens to individual calls.",
            "",
            "## Event counts by arm",
            "",
        ]
    )
    for row in rows:
        lines.append(
            f"- Pair {row['pair']} {row['arm']}: "
            + ", ".join(
                f"{kind}={count}" for kind, count in row["event_counts"].items()
            )
        )
    return "\n".join(lines) + "\n"
