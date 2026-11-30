"""Fill hook-written checkpoint rows from transcript segments.

/apply-sop hooks never read transcripts, so they write ``context_tokens`` and
``requests_since_clear`` as null. Each checkpoint joins to the first segment
boundary of the same ``session_id`` (``/clear`` keeps the id) at or after the
checkpoint's ``ts``. The filled values describe that boundary, which is stated
in ``filled_from``. A checkpoint with no matching boundary stays null and gets
a gap row; it is never zero-filled.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from datetime import datetime
from typing import Any


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def fill_checkpoints(
    checkpoints: list[dict[str, Any]],
    segments: list[dict[str, Any]],
    *,
    request_times: dict[str, list[str]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    by_session: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for segment in segments:
        if segment.get("boundary_ts"):
            by_session[segment["session_id"]].append(segment)
    for rows in by_session.values():
        rows.sort(key=lambda row: _ts(row["boundary_ts"]))
    times = {
        session: sorted(_ts(value) for value in values)
        for session, values in (request_times or {}).items()
    }

    filled: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    for checkpoint in checkpoints:
        row = dict(checkpoint)
        at = _ts(row["ts"])
        boundary = next(
            (s for s in by_session.get(row["session_id"], []) if _ts(s["boundary_ts"]) >= at),
            None,
        )
        if row.get("context_tokens") is not None and row.get("requests_since_clear") is not None:
            row["filled_from"] = "hook"
        elif boundary is None:
            row["filled_from"] = None
            gaps.append({
                "kind": "gap", "source": "claude", "scope_id": f"{row['session_id']}@{row['ts']}",
                "missing": "checkpoint_context",
                "reason": "no transcript segment boundary at or after the checkpoint",
            })
        else:
            row["context_tokens"] = boundary["context_tokens_at_boundary"]
            row["requests_since_clear"] = boundary["requests_in_segment"]
            row["filled_from"] = "next_boundary"
        session_times = times.get(row["session_id"])
        if boundary is None or session_times is None:
            row["requests_after_checkpoint"] = None
        else:
            end = _ts(boundary["boundary_ts"])
            row["requests_after_checkpoint"] = (
                bisect_right(session_times, end) - bisect_right(session_times, at)
            )
        filled.append(row)
    return filled, gaps
