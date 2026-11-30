"""Snapshot Claude and Codex usage counts into a dated measurement folder.

    python -I -m chips.measure --out Z:\\claude\\chips\\measurements --since 2026-10-31T00:00:00+00:00

Reads ``~/.claude/projects/**/*.jsonl`` and ``~/.codex/*.sqlite`` read-only.
Writes only whitelisted count rows (see ``writer.py``); a refused row aborts
that stream's write.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from chips.measure.claude import link_clear_successors, scan_claude_transcript
from chips.measure.codex import scan_codex
from chips.measure.checkpoints import fill_checkpoints
from chips.measure.writer import MeasurementRefused, validate_row, write_rows


def read_checkpoint_dir(directory: Path) -> tuple[list[dict], list[dict]]:
    """Read every ``*.jsonl`` (never ``*.tmp``) in name order; bad rows become gap rows."""
    rows: list[dict] = []
    gaps: list[dict] = []
    for path in sorted(directory.glob("*.jsonl")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict) or row.get("kind") != "checkpoint":
                    raise MeasurementRefused("not a checkpoint row")
                validate_row(row)
            except (ValueError, MeasurementRefused):
                # The row content is not copied: it may hold whatever broke validation.
                gaps.append({"kind": "gap", "source": "checkpoint_file",
                             "scope_id": f"{path.stem}:{number}", "missing": "checkpoint_row",
                             "reason": "row is not valid JSON or fails the checkpoint schema"})
                continue
            rows.append(row)
    return rows, gaps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="chips.measure")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--since", help="ISO-8601 window start (default: 30 days ago)")
    parser.add_argument("--until", help="ISO-8601 window end (default: now)")
    parser.add_argument("--home", type=Path, default=Path(os.path.expanduser("~")))
    parser.add_argument(
        "--checkpoints", type=Path,
        help="directory of hook checkpoint files (<session_id>.jsonl); *.tmp is ignored",
    )
    args = parser.parse_args(argv)

    since = (
        datetime.fromisoformat(args.since)
        if args.since else datetime.now(timezone.utc) - timedelta(days=30)
    )
    until = datetime.fromisoformat(args.until) if args.until else None
    run_dir = args.out / datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    projects = args.home / ".claude" / "projects"
    sessions, segments = [], []
    request_times: dict[str, list[str]] = {}
    for path in sorted(projects.rglob("*.jsonl")) if projects.is_dir() else []:
        times: list[str] = []
        try:
            if path.stat().st_mtime < since.timestamp():
                continue
            session, rows = scan_claude_transcript(
                path, since=since, until=until, request_times=times,
            )
        except OSError as exc:
            print(f"skip {path.name}: {exc}", file=sys.stderr)
            continue
        if session is not None:
            sessions.append(session)
            segments.extend(rows)
            request_times[session["session_id"]] = times
    # /clear starts a new transcript; attribute each clear to the session it ended.
    join_gaps_claude = link_clear_successors(sessions, segments)
    codex_rows = scan_codex(
        args.home / ".codex" / "state_5.sqlite",
        args.home / ".codex" / "thread_history_1.sqlite",
        since_epoch=int(since.timestamp()),
    )
    write_rows(run_dir, "claude_sessions", sessions)
    write_rows(run_dir, "claude_segments", segments)
    write_rows(run_dir, "claude_join_gaps", join_gaps_claude)
    write_rows(run_dir, "codex", codex_rows)
    checkpoint_count = checkpoint_gap_count = 0
    if args.checkpoints is not None:
        hook_rows, read_gaps = read_checkpoint_dir(args.checkpoints)
        filled, join_gaps = fill_checkpoints(hook_rows, segments, request_times=request_times)
        write_rows(run_dir, "checkpoints", filled)
        write_rows(run_dir, "checkpoint_gaps", read_gaps + join_gaps)
        checkpoint_count, checkpoint_gap_count = len(filled), len(read_gaps) + len(join_gaps)
    summary = {
        "since": since.isoformat(),
        "claude_sessions": len(sessions),
        "claude_segments": len(segments),
        "claude_join_gaps": len(join_gaps_claude),
        "claude_context_tokens": sum(s["context_tokens_total"] for s in sessions),
        "claude_requests": sum(s["requests"] for s in sessions),
        "codex_threads": sum(1 for r in codex_rows if r["kind"] == "codex_thread"),
        "codex_tokens_used": sum(r["tokens_used_total"] for r in codex_rows if r["kind"] == "codex_thread"),
        "gaps": sum(1 for r in codex_rows if r["kind"] == "gap"),
        "checkpoints": checkpoint_count,
        "checkpoint_gaps": checkpoint_gap_count,
        "out": str(run_dir),
    }
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
