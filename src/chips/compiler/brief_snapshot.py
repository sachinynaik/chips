"""Versioned, lossless, JSON-safe snapshots of complete context briefs."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Mapping
from uuid import UUID

from chips.compiler.evidence_bundle_persistence import (
    evidence_bundle_from_payload,
    evidence_bundle_to_payload,
)
from chips.compiler.file_selection import (
    FileSelection,
    FileSelectionOrigin,
    SelectedFile,
    is_admissible_repository_path,
)
from chips.compiler.models import ContextBrief, RankedSignal, RetrievedItems, SourceStatus


CONTEXT_BRIEF_SNAPSHOT_SCHEMA_VERSION = 2
_SOURCE_STATUSES = {"not_provided", "not_configured", "available", "unavailable", "error"}


def _json_safe(value: Any, *, field: str) -> Any:
    """Return a canonical JSON tree or reject values that cannot persist losslessly."""
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{field} must not contain a non-finite float")
        return value
    if isinstance(value, Mapping):
        if any(not isinstance(key, str) for key in value):
            raise ValueError(f"{field} object keys must be strings")
        return {
            key: _json_safe(value[key], field=f"{field}.{key}")
            for key in sorted(value)
        }
    if isinstance(value, (list, tuple)):
        return [_json_safe(item, field=field) for item in value]
    raise ValueError(f"{field} must be JSON-safe")


def _require_mapping(value: Any, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise ValueError(f"{field} must be an object")
    return value


def _require_string(value: Any, field: str, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    return value


def _require_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    return value


def _require_list(value: Any, field: str) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list")
    return value


def _decode_datetime(value: Any, field: str, *, nullable: bool = False) -> datetime | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO datetime string")
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} has invalid datetime") from exc


def _decode_string_list(value: Any, field: str) -> list[str]:
    values = _require_list(value, field)
    if any(not isinstance(item, str) for item in values):
        raise ValueError(f"{field} must contain only strings")
    return list(values)


def _retrieved_to_snapshot(retrieved: RetrievedItems) -> dict[str, Any]:
    return {
        "diffs": _json_safe(retrieved.diffs, field="retrieved.diffs"),
        "files": _decode_string_list(retrieved.files, "retrieved.files"),
        "memories": _json_safe(retrieved.memories, field="retrieved.memories"),
        "symbols": _decode_string_list(retrieved.symbols, "retrieved.symbols"),
        "tests": _decode_string_list(retrieved.tests, "retrieved.tests"),
        "traces": _json_safe(retrieved.traces, field="retrieved.traces"),
    }


def _retrieved_from_snapshot(value: Any) -> RetrievedItems:
    payload = _require_mapping(value, "retrieved")
    required = ("memories", "files", "symbols", "traces", "tests", "diffs")
    for field in required:
        if field not in payload:
            raise ValueError(f"retrieved missing {field}")
    memories = _require_list(payload["memories"], "retrieved.memories")
    traces = _require_list(payload["traces"], "retrieved.traces")
    diffs = _require_list(payload["diffs"], "retrieved.diffs")
    if any(not isinstance(item, Mapping) for item in (*memories, *traces, *diffs)):
        raise ValueError("retrieved object layers must contain objects")
    return RetrievedItems(
        memories=_json_safe(memories, field="retrieved.memories"),
        files=_decode_string_list(payload["files"], "retrieved.files"),
        symbols=_decode_string_list(payload["symbols"], "retrieved.symbols"),
        traces=_json_safe(traces, field="retrieved.traces"),
        tests=_decode_string_list(payload["tests"], "retrieved.tests"),
        diffs=_json_safe(diffs, field="retrieved.diffs"),
    )


def _source_status_to_snapshot(source: SourceStatus) -> dict[str, Any]:
    return {
        "checked_at": source.checked_at.isoformat() if source.checked_at else None,
        "detail": source.detail,
        "status": source.status,
    }


def _source_status_from_snapshot(value: Any, field: str) -> SourceStatus:
    payload = _require_mapping(value, field)
    status = _require_string(payload.get("status"), f"{field}.status")
    if status not in _SOURCE_STATUSES:
        raise ValueError(f"source {field} has invalid status")
    detail = _require_string(payload.get("detail", ""), f"{field}.detail")
    assert detail is not None
    return SourceStatus(
        status=status,  # type: ignore[arg-type]
        detail=detail,
        checked_at=_decode_datetime(payload.get("checked_at"), f"{field}.checked_at", nullable=True),
    )


def _file_selection_to_snapshot(selection: FileSelection) -> dict[str, Any]:
    return {
        "origin": selection.origin.value,
        "repository_id": str(selection.repository_id) if selection.repository_id else None,
        "candidate_limit": selection.candidate_limit,
        "items": [
            {"path": item.path, "source_commit_ids": list(item.source_commit_ids)}
            for item in selection.items
        ],
        "rejected_candidate_count": selection.rejected_candidate_count,
    }


def _file_selection_from_snapshot(value: Any) -> FileSelection:
    payload = _require_mapping(value, "file_selection")
    required = ("origin", "repository_id", "candidate_limit", "items", "rejected_candidate_count")
    for field in required:
        if field not in payload:
            raise ValueError(f"file_selection missing {field}")
    try:
        origin = FileSelectionOrigin(_require_string(payload["origin"], "file_selection.origin"))
    except ValueError as exc:
        raise ValueError("file_selection has invalid origin") from exc
    raw_repository_id = _require_string(
        payload["repository_id"], "file_selection.repository_id", nullable=True
    )
    try:
        repository_id = UUID(raw_repository_id) if raw_repository_id is not None else None
    except ValueError as exc:
        raise ValueError("file_selection has invalid repository_id") from exc
    candidate_limit = payload["candidate_limit"]
    if candidate_limit is not None and (
        not isinstance(candidate_limit, int)
        or isinstance(candidate_limit, bool)
        or candidate_limit < 1
    ):
        raise ValueError("file_selection.candidate_limit must be a positive integer or null")
    rejected_candidate_count = _require_int(
        payload["rejected_candidate_count"], "file_selection.rejected_candidate_count"
    )
    if rejected_candidate_count < 0:
        raise ValueError("file_selection.rejected_candidate_count must be non-negative")
    items: list[SelectedFile] = []
    for index, raw_item in enumerate(_require_list(payload["items"], "file_selection.items")):
        item = _require_mapping(raw_item, f"file_selection.items[{index}]")
        path = _require_string(item.get("path"), f"file_selection.items[{index}].path")
        assert path is not None
        if not is_admissible_repository_path(path):
            raise ValueError(f"file_selection.items[{index}] has invalid repository path")
        sources = _decode_string_list(
            item.get("source_commit_ids"), f"file_selection.items[{index}].source_commit_ids"
        )
        # F1: inferred items are always source-linked; caller-pinned (explicit)
        # items carry a revision only when their files were clean at HEAD.
        if (
            (origin is FileSelectionOrigin.INFERRED and not sources)
            or any(not source.strip() for source in sources)
        ):
            raise ValueError(
                f"file_selection.items[{index}] must have nonblank source_commit_ids"
            )
        if len(sources) != len(set(sources)):
            raise ValueError(f"file_selection.items[{index}] must have unique source_commit_ids")
        items.append(SelectedFile(path=path, source_commit_ids=tuple(sources)))
    if origin is FileSelectionOrigin.INFERRED and (repository_id is None or candidate_limit is None):
        raise ValueError("inferred file_selection requires repository_id and candidate_limit")
    return FileSelection(
        origin=origin,
        repository_id=repository_id,
        candidate_limit=candidate_limit,
        items=tuple(items),
        rejected_candidate_count=rejected_candidate_count,
    )


def context_brief_to_snapshot(brief: ContextBrief) -> dict[str, Any]:
    """Serialize every ``ContextBrief`` field into the canonical persisted shape."""
    return {
        "schema_version": CONTEXT_BRIEF_SNAPSHOT_SCHEMA_VERSION,
        "brief_schema_version": brief.schema_version,
        "brief_id": str(brief.brief_id),
        "task": brief.task,
        "scope": brief.scope,
        "generated_at": brief.generated_at.isoformat(),
        "latency_ms": brief.latency_ms,
        "task_kind": brief.task_kind,
        "retrieved": _retrieved_to_snapshot(brief.retrieved),
        "ranked_signals": [
            {
                "item_id": signal.item_id,
                "item_type": signal.item_type,
                "score": signal.score,
                "signal_breakdown": _json_safe(
                    signal.signal_breakdown, field="ranked_signals.signal_breakdown"
                ),
            }
            for signal in brief.ranked_signals
        ],
        "hard_constraints": _decode_string_list(brief.hard_constraints, "hard_constraints"),
        "compressed_context": brief.compressed_context,
        "tenant_id": brief.tenant_id,
        "data_sources": {
            name: _source_status_to_snapshot(brief.data_sources[name])
            for name in sorted(brief.data_sources)
        },
        "compression_trace": _json_safe(brief.compression_trace, field="compression_trace"),
        "forbidden_edits": _decode_string_list(brief.forbidden_edits, "forbidden_edits"),
        "allowed_edits": _decode_string_list(brief.allowed_edits, "allowed_edits"),
        "governor_decision": _json_safe(brief.governor_decision, field="governor_decision"),
        "file_selection": _file_selection_to_snapshot(brief.file_selection),
        "evidence_bundle": (
            _json_safe(evidence_bundle_to_payload(brief.evidence_bundle), field="evidence_bundle")
            if brief.evidence_bundle is not None
            else None
        ),
    }


def context_brief_from_snapshot(snapshot: Mapping[str, Any]) -> ContextBrief:
    """Decode a complete brief snapshot; corrupted persisted material fails closed."""
    payload = _require_mapping(snapshot, "context brief snapshot")
    snapshot_schema_version = payload.get("schema_version")
    if snapshot_schema_version not in (1, CONTEXT_BRIEF_SNAPSHOT_SCHEMA_VERSION):
        raise ValueError("unsupported context brief snapshot schema_version")
    try:
        brief_id = UUID(str(payload["brief_id"]))
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError("context brief snapshot has invalid brief_id") from exc

    required = (
        "brief_schema_version", "task", "scope", "generated_at", "latency_ms", "task_kind",
        "retrieved", "ranked_signals", "hard_constraints", "compressed_context", "tenant_id",
        "data_sources", "compression_trace", "forbidden_edits", "allowed_edits",
        "governor_decision", "evidence_bundle",
    )
    if snapshot_schema_version == CONTEXT_BRIEF_SNAPSHOT_SCHEMA_VERSION:
        required += ("file_selection",)
    for field in required:
        if field not in payload:
            raise ValueError(f"context brief snapshot missing {field}")

    ranked_signals: list[RankedSignal] = []
    for index, raw_signal in enumerate(_require_list(payload["ranked_signals"], "ranked_signals")):
        signal = _require_mapping(raw_signal, f"ranked_signals[{index}]")
        for field in ("item_id", "item_type", "score", "signal_breakdown"):
            if field not in signal:
                raise ValueError(f"ranked_signals[{index}] missing {field}")
        score = signal["score"]
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score):
            raise ValueError(f"ranked_signals[{index}].score must be finite numeric")
        ranked_signals.append(
            RankedSignal(
                item_id=_require_string(signal["item_id"], f"ranked_signals[{index}].item_id"),  # type: ignore[arg-type]
                item_type=_require_string(signal["item_type"], f"ranked_signals[{index}].item_type"),  # type: ignore[arg-type]
                score=float(score),
                signal_breakdown=_json_safe(
                    _require_mapping(signal["signal_breakdown"], f"ranked_signals[{index}].signal_breakdown"),
                    field=f"ranked_signals[{index}].signal_breakdown",
                ),
            )
        )

    raw_sources = _require_mapping(payload["data_sources"], "data_sources")
    sources = {
        name: _source_status_from_snapshot(raw_sources[name], f"data_sources.{name}")
        for name in sorted(raw_sources)
    }
    raw_bundle = payload["evidence_bundle"]
    try:
        evidence_bundle = (
            evidence_bundle_from_payload(_require_mapping(raw_bundle, "evidence bundle"))
            if raw_bundle is not None
            else None
        )
    except ValueError as exc:
        raise ValueError(f"malformed evidence bundle: {exc}") from exc
    if evidence_bundle is not None and evidence_bundle.bundle_id != brief_id:
        raise ValueError("malformed evidence bundle: bundle_id must match brief_id")

    file_selection = (
        _file_selection_from_snapshot(payload["file_selection"])
        if snapshot_schema_version == CONTEXT_BRIEF_SNAPSHOT_SCHEMA_VERSION
        else FileSelection(
            origin=FileSelectionOrigin.UNAVAILABLE,
            repository_id=None,
            candidate_limit=None,
            items=(),
        )
    )

    compression_trace = _require_mapping(payload["compression_trace"], "compression_trace")
    if any(not isinstance(value, list) or any(not isinstance(item, str) for item in value)
           for value in compression_trace.values()):
        raise ValueError("compression_trace must map strings to string lists")
    return ContextBrief(
        brief_id=brief_id,
        task=_require_string(payload["task"], "task"),  # type: ignore[arg-type]
        scope=_require_string(payload["scope"], "scope", nullable=True),
        generated_at=_decode_datetime(payload["generated_at"], "generated_at"),  # type: ignore[arg-type]
        latency_ms=_require_int(payload["latency_ms"], "latency_ms"),
        task_kind=_require_string(payload["task_kind"], "task_kind"),  # type: ignore[arg-type]
        retrieved=_retrieved_from_snapshot(payload["retrieved"]),
        ranked_signals=ranked_signals,
        hard_constraints=_decode_string_list(payload["hard_constraints"], "hard_constraints"),
        compressed_context=_require_string(payload["compressed_context"], "compressed_context"),  # type: ignore[arg-type]
        tenant_id=_require_string(payload["tenant_id"], "tenant_id", nullable=True),
        data_sources=sources,
        schema_version=_require_int(payload["brief_schema_version"], "brief_schema_version"),
        compression_trace={key: list(value) for key, value in compression_trace.items()},
        forbidden_edits=_decode_string_list(payload["forbidden_edits"], "forbidden_edits"),
        allowed_edits=_decode_string_list(payload["allowed_edits"], "allowed_edits"),
        governor_decision=_json_safe(
            _require_mapping(payload["governor_decision"], "governor_decision"),
            field="governor_decision",
        ),
        file_selection=file_selection,
        evidence_bundle=evidence_bundle,
    )
