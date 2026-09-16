"""Pure historical-task replay contracts and brief/run comparison metrics.

Accepted revisions provide evaluation truth only. They are deliberately absent
from the task input supplied to a compiler or coding agent.
"""

from __future__ import annotations

import json
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from chips.compiler.models import ContextBrief


EvaluationArm = Literal["baseline", "chips"]
_FORBIDDEN_TASK_FIELDS = frozenset({"accepted_patch", "accepted_diff", "diff", "patch_content"})
_TELEMETRY_FIELDS = (
    "tool_calls",
    "input_tokens",
    "output_tokens",
    "cached_tokens",
    "tool_errors",
    "repair_loops",
)


def _validate_telemetry(field_name: str, value: int | None) -> None:
    if value is None:
        return
    if type(value) is not int or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer or None")


def _relative_posix_paths(paths: tuple[str, ...], *, field_name: str) -> tuple[str, ...]:
    if not paths:
        return ()
    normalized: list[str] = []
    for path in paths:
        if not path or "\\" in path or path.startswith("/") or ":" in path:
            raise ValueError(f"{field_name} must contain repository-relative POSIX paths")
        normalized.append(path)
    if len(set(normalized)) != len(normalized):
        raise ValueError(f"{field_name} must not contain duplicates")
    return tuple(normalized)


@dataclass(frozen=True)
class HistoricalTask:
    """A pre-fix task with post-fix truth retained solely for scoring."""

    task_id: str
    task_text: str
    pre_fix_revision: str
    accepted_revision: str
    expected_paths: tuple[str, ...]
    relevant_tests: tuple[str, ...] = ()
    task_kind: str = "unknown"
    source_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.task_id.strip() or not self.task_text.strip():
            raise ValueError("task_id and task_text are required")
        if not self.pre_fix_revision.strip() or not self.accepted_revision.strip():
            raise ValueError("pre_fix_revision and accepted_revision are required")
        if self.pre_fix_revision == self.accepted_revision:
            raise ValueError("pre_fix_revision and accepted_revision must be distinct")
        if not self.expected_paths:
            raise ValueError("expected_paths are required evaluation truth")
        object.__setattr__(
            self,
            "expected_paths",
            _relative_posix_paths(self.expected_paths, field_name="expected_paths"),
        )
        object.__setattr__(
            self,
            "relevant_tests",
            _relative_posix_paths(self.relevant_tests, field_name="relevant_tests"),
        )


@dataclass(frozen=True)
class CorpusManifest:
    """Canonical registration record for a historical evaluation corpus."""

    task_ids: tuple[str, ...]
    fingerprint: str
    schema_version: int = 1


def _canonical_task_payload(task: HistoricalTask) -> dict[str, object]:
    return {
        "task_id": task.task_id,
        "task_text": task.task_text,
        "pre_fix_revision": task.pre_fix_revision,
        "accepted_revision": task.accepted_revision,
        "expected_paths": list(task.expected_paths),
        "relevant_tests": list(task.relevant_tests),
        "task_kind": task.task_kind,
        "source_refs": list(task.source_refs),
    }


def build_corpus_manifest(tasks: tuple[HistoricalTask, ...]) -> CorpusManifest:
    """Fingerprint the complete corpus definition independently of input ordering."""
    ordered = tuple(sorted(tasks, key=lambda task: task.task_id))
    task_ids = tuple(task.task_id for task in ordered)
    if len(task_ids) != len(set(task_ids)):
        raise ValueError("corpus manifest requires unique task IDs")
    canonical = json.dumps(
        [_canonical_task_payload(task) for task in ordered],
        sort_keys=True,
        separators=(",", ":"),
    )
    return CorpusManifest(
        task_ids=task_ids,
        fingerprint=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    )


def verify_corpus_manifest(tasks: tuple[HistoricalTask, ...], manifest: CorpusManifest) -> None:
    """Fail closed when the registered corpus differs from the replay input."""
    if manifest.schema_version != 1:
        raise ValueError("unsupported corpus manifest schema_version")
    actual = build_corpus_manifest(tasks)
    if actual.task_ids != manifest.task_ids:
        raise ValueError("corpus task IDs differ from manifest")
    if actual.fingerprint != manifest.fingerprint:
        raise ValueError("corpus fingerprint differs from manifest")


def load_corpus_manifest(path: Path) -> CorpusManifest:
    """Load a committed corpus manifest without silently accepting malformed data."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("corpus manifest must be a JSON object")
    task_ids = payload.get("task_ids")
    fingerprint = payload.get("fingerprint")
    schema_version = payload.get("schema_version", 1)
    if (
        not isinstance(task_ids, list)
        or not all(isinstance(task_id, str) and task_id for task_id in task_ids)
        or len(task_ids) != len(set(task_ids))
        or tuple(sorted(task_ids)) != tuple(task_ids)
        or not isinstance(fingerprint, str)
        or len(fingerprint) != 64
        or not isinstance(schema_version, int)
    ):
        raise ValueError("corpus manifest has an invalid shape")
    return CorpusManifest(
        task_ids=tuple(task_ids),
        fingerprint=fingerprint,
        schema_version=schema_version,
    )


def load_registered_corpus(corpus_path: Path, manifest_path: Path) -> tuple[HistoricalTask, ...]:
    """Load a corpus only after confirming its committed registration manifest."""
    tasks = load_corpus(corpus_path)
    verify_corpus_manifest(tasks, load_corpus_manifest(manifest_path))
    return tasks


@dataclass(frozen=True)
class BriefEvaluation:
    task_id: str
    file_recall: float
    test_recall: float
    retrieved_paths: tuple[str, ...]
    retrieved_tests: tuple[str, ...]
    brief_characters: int
    brief_latency_ms: int


@dataclass(frozen=True)
class AgentRun:
    """Externally observed coding-agent execution metrics, not self-reported confidence."""

    task_id: str
    arm: EvaluationArm
    file_recall: float
    test_recall: float
    tool_calls: int | None
    elapsed_seconds: float
    verification_passed: bool
    completed: bool
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    tool_errors: int | None = None
    repair_loops: int | None = None

    def __post_init__(self) -> None:
        if self.arm not in {"baseline", "chips"}:
            raise ValueError("arm must be baseline or chips")
        if not 0.0 <= self.file_recall <= 1.0 or not 0.0 <= self.test_recall <= 1.0:
            raise ValueError("recall values must be between zero and one")
        if self.elapsed_seconds < 0:
            raise ValueError("elapsed_seconds must not be negative")
        for field_name in _TELEMETRY_FIELDS:
            _validate_telemetry(field_name, getattr(self, field_name))


@dataclass(frozen=True)
class RunComparison:
    task_id: str
    file_recall_delta: float
    test_recall_delta: float
    tool_call_delta: int | None
    elapsed_seconds_delta: float
    verification_pass_delta: int
    completion_delta: int
    input_tokens_delta: int | None = None
    output_tokens_delta: int | None = None
    cached_tokens_delta: int | None = None
    tool_errors_delta: int | None = None
    repair_loops_delta: int | None = None


def _observed_delta(baseline: int | None, chips: int | None) -> int | None:
    """Compare only metrics observed by the harness in both evaluation arms."""
    if baseline is None or chips is None:
        return None
    return chips - baseline


def evaluate_brief(task: HistoricalTask, brief: ContextBrief) -> BriefEvaluation:
    """Score compiler output using accepted-change paths/tests as held-out truth."""
    expected_paths = set(task.expected_paths)
    expected_tests = set(task.relevant_tests)
    selected_paths = tuple(path for path in brief.retrieved.files if path in expected_paths)
    selected_tests = tuple(test for test in brief.retrieved.tests if test in expected_tests)
    return BriefEvaluation(
        task_id=task.task_id,
        file_recall=round(len(set(selected_paths)) / len(expected_paths), 4),
        test_recall=round(len(set(selected_tests)) / len(expected_tests), 4)
        if expected_tests
        else 1.0,
        retrieved_paths=selected_paths,
        retrieved_tests=selected_tests,
        brief_characters=len(brief.compressed_context),
        brief_latency_ms=brief.latency_ms,
    )


def load_corpus(path: Path) -> tuple[HistoricalTask, ...]:
    """Load JSONL pre-fix tasks while rejecting accidental post-fix leakage."""
    tasks: list[HistoricalTask] = []
    task_ids: set[str] = set()
    for line_number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        if not line.strip():
            continue
        payload = json.loads(line)
        if not isinstance(payload, dict):
            raise ValueError(f"corpus line {line_number} must be a JSON object")
        forbidden = _FORBIDDEN_TASK_FIELDS.intersection(payload)
        if forbidden:
            names = ", ".join(sorted(forbidden))
            raise ValueError(f"corpus line {line_number} contains forbidden evaluation-truth fields: {names}")
        task = HistoricalTask(
            task_id=str(payload["task_id"]),
            task_text=str(payload["task_text"]),
            pre_fix_revision=str(payload["pre_fix_revision"]),
            accepted_revision=str(payload["accepted_revision"]),
            expected_paths=tuple(payload["expected_paths"]),
            relevant_tests=tuple(payload.get("relevant_tests", ())),
            task_kind=str(payload.get("task_kind", "unknown")),
            source_refs=tuple(payload.get("source_refs", ())),
        )
        if task.task_id in task_ids:
            raise ValueError(f"duplicate task_id in corpus: {task.task_id}")
        task_ids.add(task.task_id)
        tasks.append(task)
    return tuple(tasks)


def compare_runs(baseline: AgentRun, chips: AgentRun) -> RunComparison:
    """Compare fixed-arm runs of the same task; lower tool/time deltas are better."""
    if baseline.task_id != chips.task_id:
        raise ValueError("baseline and chips runs must belong to the same task")
    if (baseline.arm, chips.arm) != ("baseline", "chips"):
        raise ValueError("runs must be ordered baseline/chips")
    return RunComparison(
        task_id=baseline.task_id,
        file_recall_delta=round(chips.file_recall - baseline.file_recall, 4),
        test_recall_delta=round(chips.test_recall - baseline.test_recall, 4),
        tool_call_delta=_observed_delta(baseline.tool_calls, chips.tool_calls),
        elapsed_seconds_delta=round(chips.elapsed_seconds - baseline.elapsed_seconds, 4),
        verification_pass_delta=int(chips.verification_passed) - int(baseline.verification_passed),
        completion_delta=int(chips.completed) - int(baseline.completed),
        input_tokens_delta=_observed_delta(baseline.input_tokens, chips.input_tokens),
        output_tokens_delta=_observed_delta(baseline.output_tokens, chips.output_tokens),
        cached_tokens_delta=_observed_delta(baseline.cached_tokens, chips.cached_tokens),
        tool_errors_delta=_observed_delta(baseline.tool_errors, chips.tool_errors),
        repair_loops_delta=_observed_delta(baseline.repair_loops, chips.repair_loops),
    )
