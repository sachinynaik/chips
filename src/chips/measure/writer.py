"""Write measurement rows as JSONL only if every row is a whitelisted count row.

The whole write is refused (nothing touches disk) when any row has an unknown
field, a free-text-shaped string, or a secret-shaped value.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable


class MeasurementRefused(ValueError):
    """A row would carry content that measurement must never store."""


_COMMON = {"kind", "agent", "session_id", "repo", "repo_resolved_by", "cwd_leaf"}
_FIELDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    # kind: (allowed fields, required fields)
    "claude_session": (frozenset(_COMMON | {
        "start", "end", "requests", "user_prompts", "clears", "compactions", "input_tokens",
        "cache_write_tokens", "cache_read_tokens", "output_tokens", "context_tokens_total",
        "peak_context_tokens", "subagent", "derived_from", "derived_via", "join",
    }), frozenset({"kind", "session_id"})),
    "claude_segment": (frozenset(_COMMON | {
        "segment_index", "boundary", "boundary_ts", "requests_in_segment",
        "context_tokens_at_boundary", "deferral_asked",
    }), frozenset({"kind", "session_id", "segment_index", "boundary"})),
    "codex_thread": (frozenset(_COMMON | {
        "thread_id", "model", "created_epoch", "updated_epoch", "tokens_used_total", "turns",
        "turn_duration_ms_total", "user_messages", "compactions", "items_by_type",
    }), frozenset({"kind", "thread_id"})),
    "gap": (frozenset({"kind", "source", "scope_id", "missing", "reason"}),
            frozenset({"kind", "source", "scope_id", "missing", "reason"})),
    "checkpoint": (frozenset(_COMMON | {
        "ts", "context_tokens", "requests_since_clear", "deferral_asked", "brief_served",
        "brief_tokens", "brief_id", "filled_from", "requests_after_checkpoint",
    }), frozenset({
        "kind", "agent", "session_id", "ts", "context_tokens", "requests_since_clear",
        "deferral_asked", "brief_served",
    })),
}
# Gap reasons are fixed sentences written by this package, not observed text.
_PROSE_FIELDS = {"reason"}

_SECRETS = re.compile(
    r"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*KEY"
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}|xox[baprs]-[A-Za-z0-9-]{10,}"
)
_IDENTIFIER = re.compile(r"[A-Za-z0-9._:+\-/@]{1,200}")


def _check_value(field: str, value: Any) -> None:
    if isinstance(value, dict):
        for key, inner in value.items():
            _check_value(field, key)
            _check_value(field, inner)
        return
    if not isinstance(value, str):
        if value is None or isinstance(value, (bool, int, float)):
            return
        raise MeasurementRefused(f"field {field!r} has a non-scalar value")
    if _SECRETS.search(value):
        raise MeasurementRefused(f"field {field!r} holds a secret-shaped value")
    if field not in _PROSE_FIELDS and not _IDENTIFIER.fullmatch(value):
        raise MeasurementRefused(f"field {field!r} holds free text")


def validate_row(row: dict[str, Any]) -> None:
    spec = _FIELDS.get(row.get("kind"))  # type: ignore[arg-type]
    if spec is None:
        raise MeasurementRefused(f"unknown row kind {row.get('kind')!r}")
    allowed, required = spec
    unknown = set(row) - allowed
    if unknown:
        raise MeasurementRefused(f"unknown fields {sorted(unknown)}")
    missing = required - set(row)
    if missing:
        raise MeasurementRefused(f"missing fields {sorted(missing)}")
    for field, value in row.items():
        _check_value(field, value)


def write_rows(out_dir: Path, stream: str, rows: Iterable[dict[str, Any]]) -> Path:
    """Validate every row, then append them to ``<out_dir>/<stream>.jsonl``."""
    if not _IDENTIFIER.fullmatch(stream) or "/" in stream:
        raise MeasurementRefused("invalid stream name")
    materialized = list(rows)
    for row in materialized:
        validate_row(row)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{stream}.jsonl"
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        for row in materialized:
            handle.write(json.dumps(row, sort_keys=True, ensure_ascii=True) + "\n")
    return path
