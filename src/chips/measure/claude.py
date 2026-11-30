"""Measure one Claude Code transcript: a session row plus one row per segment.

A segment ends at ``/clear`` (recorded inline as a user entry carrying the
``/clear`` command marker), at a compaction summary, or at the end of the file.
Only counts, ids and the repo folder name leave this module: message text is
inspected solely to recognise markers and is never copied.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from chips.measure.repo import cwd_leaf, resolve_repo

_CLEAR_MARKER = "<command-name>/clear</command-name>"


def _parse_ts(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _is_clear(content: object) -> bool:
    if isinstance(content, str):
        return _CLEAR_MARKER in content
    if isinstance(content, list):
        return any(
            isinstance(part, dict) and part.get("type") == "text"
            and _CLEAR_MARKER in (part.get("text") or "")
            for part in content
        )
    return False


def _is_typed_prompt(entry: dict, content: object) -> bool:
    if entry.get("isMeta") or entry.get("isCompactSummary"):
        return False
    if isinstance(content, str):
        return not content.startswith("<")
    if isinstance(content, list):
        return any(
            isinstance(part, dict) and part.get("type") == "text"
            and not (part.get("text") or "").startswith("<")
            for part in content
        )
    return False


def _context(usage: dict) -> int:
    return (
        int(usage.get("input_tokens") or 0)
        + int(usage.get("cache_creation_input_tokens") or 0)
        + int(usage.get("cache_read_input_tokens") or 0)
    )


Resolver = Callable[[str | None], tuple[str | None, str]]


def scan_claude_transcript(
    path: Path, *, since: datetime, until: datetime | None = None,
    resolve: Resolver = resolve_repo,
    request_times: list[str] | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Return (session row, segment rows), or (None, []) when nothing is in the window.

    ``request_times``, when given, collects each counted request's ISO timestamp
    for in-memory joins (checkpoint deferral counts). It is never written out.
    """
    session_id = path.stem
    seen: set[str] = set()
    totals = {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0}
    peak = 0
    user_prompts = clears = compactions = 0
    cwd: str | None = None
    first = last = None
    segments: list[dict[str, Any]] = []
    seg_requests = 0
    seg_last_context = 0
    last_request_ts: datetime | None = None
    # CC 2.1.332: /clear starts a NEW transcript whose head carries a
    # ``derived-from`` record naming the cleared session (via "clear").
    derived_from: str | None = None
    derived_via: str | None = None
    clear_at_start = False

    def close_segment(boundary: str, at: datetime | None) -> None:
        nonlocal seg_requests, seg_last_context
        if seg_requests == 0:
            return
        segments.append({
            "kind": "claude_segment",
            "session_id": session_id,
            "segment_index": len(segments),
            "boundary": boundary,
            "boundary_ts": at.isoformat() if at else None,
            "requests_in_segment": seg_requests,
            "context_tokens_at_boundary": seg_last_context,
            "deferral_asked": None,
        })
        seg_requests = 0
        seg_last_context = 0

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            if entry.get("type") == "derived-from" and derived_from is None:
                for source in entry.get("sessions") or []:
                    if isinstance(source, dict) and isinstance(source.get("id"), str):
                        derived_from = source["id"]
                        derived_via = source.get("via") if isinstance(source.get("via"), str) else None
                        break
                continue
            ts = _parse_ts(entry.get("timestamp"))
            if ts is None or ts < since or (until is not None and ts > until):
                continue
            first = first or ts
            last = ts
            if cwd is None and isinstance(entry.get("cwd"), str) and entry["cwd"]:
                cwd = entry["cwd"]
            message = entry.get("message") or {}
            if entry.get("isCompactSummary"):
                compactions += 1
                close_segment("compaction", ts)
                continue
            kind = entry.get("type")
            if kind == "assistant":
                usage = message.get("usage")
                message_id = str(message.get("id") or entry.get("uuid") or "")
                if not isinstance(usage, dict) or message_id in seen:
                    continue
                seen.add(message_id)
                totals["input"] += int(usage.get("input_tokens") or 0)
                totals["cache_write"] += int(usage.get("cache_creation_input_tokens") or 0)
                totals["cache_read"] += int(usage.get("cache_read_input_tokens") or 0)
                totals["output"] += int(usage.get("output_tokens") or 0)
                context = _context(usage)
                peak = max(peak, context)
                seg_requests += 1
                seg_last_context = context
                last_request_ts = ts
                if request_times is not None:
                    request_times.append(ts.isoformat())
            elif kind == "user":
                content = message.get("content")
                if _is_clear(content):
                    if not seen:
                        # The clear that created this transcript ended the
                        # predecessor's segment, not one of ours.
                        clear_at_start = True
                        continue
                    clears += 1
                    close_segment("clear", ts)
                elif _is_typed_prompt(entry, content):
                    user_prompts += 1

    if not seen:
        return None, []
    close_segment("end", last_request_ts)
    repo, resolved_by = resolve(cwd)
    for segment in segments:
        segment["repo"] = repo
    context_total = totals["input"] + totals["cache_write"] + totals["cache_read"]
    session = {
        "kind": "claude_session",
        "agent": "claude",
        "session_id": session_id,
        "repo": repo,
        "repo_resolved_by": resolved_by,
        "cwd_leaf": cwd_leaf(cwd),
        "start": first.isoformat() if first else None,
        "end": last.isoformat() if last else None,
        "requests": len(seen),
        "user_prompts": user_prompts,
        "clears": clears,
        "compactions": compactions,
        "input_tokens": totals["input"],
        "cache_write_tokens": totals["cache_write"],
        "cache_read_tokens": totals["cache_read"],
        "output_tokens": totals["output"],
        "context_tokens_total": context_total,
        "peak_context_tokens": peak,
        "subagent": "subagents" in path.parts,
        "derived_from": derived_from,
        "derived_via": derived_via,
        "join": "derived" if derived_from else ("unjoined" if clear_at_start else "root"),
    }
    return session, segments


def link_clear_successors(
    sessions: list[dict[str, Any]], segments: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Attribute each clear to the session it ended; report unjoinable ones as gaps.

    A successor born from ``/clear`` moves one clear onto its predecessor and
    relabels the predecessor's final segment boundary from ``end`` to ``clear``.
    """
    by_id = {s["session_id"]: s for s in sessions}
    last_segment: dict[str, dict[str, Any]] = {}
    for segment in segments:
        current = last_segment.get(segment["session_id"])
        if current is None or segment["segment_index"] > current["segment_index"]:
            last_segment[segment["session_id"]] = segment
    gaps: list[dict[str, Any]] = []
    for session in sessions:
        if session.get("join") == "unjoined":
            gaps.append({"kind": "gap", "source": "claude_transcript", "scope_id": session["session_id"],
                         "missing": "derived_from",
                         "reason": "transcript starts with /clear but has no derived-from record"})
            continue
        if session.get("derived_via") != "clear":
            continue
        parent = by_id.get(session["derived_from"])
        if parent is None:
            gaps.append({"kind": "gap", "source": "claude_transcript", "scope_id": session["session_id"],
                         "missing": "predecessor_session",
                         "reason": "derived-from names a session outside this scan"})
            continue
        parent["clears"] += 1
        tail = last_segment.get(parent["session_id"])
        if tail is not None and tail["boundary"] == "end":
            tail["boundary"] = "clear"
    return gaps
