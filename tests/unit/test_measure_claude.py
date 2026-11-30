"""Claude transcript measurement: counts only, segmented at /clear and compaction."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from chips.measure.claude import scan_claude_transcript

SINCE = datetime(2026, 1, 1, tzinfo=timezone.utc)
PLANTED_PROMPT = "please refactor the PLANTED_PROMPT_TEXT module"


def _assistant(ts: str, mid: str, inp: int, cw: int, cr: int, out: int) -> dict:
    return {
        "type": "assistant", "timestamp": ts, "cwd": "C:\\sachinynaik\\spacemate_chat_system",
        "message": {
            "id": mid, "model": "claude-opus-5-5",
            "usage": {"input_tokens": inp, "cache_creation_input_tokens": cw,
                      "cache_read_input_tokens": cr, "output_tokens": out},
            "content": [{"type": "text", "text": "PLANTED_ASSISTANT_TEXT"}],
        },
    }


def _user(ts: str, content) -> dict:
    return {"type": "user", "timestamp": ts, "message": {"content": content}}


def _write(tmp_path: Path, entries: list[dict]) -> Path:
    path = tmp_path / "projects" / "C--repo" / "abc-session.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)  # conftest tmp_path is reused per test name
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    return path


def _transcript(tmp_path: Path) -> Path:
    return _write(tmp_path, [
        _user("2026-11-30T10:00:00Z", PLANTED_PROMPT),
        _assistant("2026-11-30T10:00:01Z", "m1", 10, 1000, 0, 50),
        _assistant("2026-11-30T10:00:02Z", "m2", 10, 0, 1000, 60),
        # streaming duplicate of m2 must not double-count
        _assistant("2026-11-30T10:00:02Z", "m2", 10, 0, 1000, 60),
        _user("2026-11-30T10:05:00Z", "<command-name>/clear</command-name>"),
        _user("2026-11-30T10:05:01Z", "second task text"),
        _assistant("2026-11-30T10:05:02Z", "m3", 5, 200, 0, 20),
        {"type": "user", "timestamp": "2026-11-30T10:06:00Z", "isCompactSummary": True,
         "message": {"content": "PLANTED_SUMMARY"}},
        _assistant("2026-11-30T10:06:01Z", "m4", 5, 100, 200, 30),
    ])


def test_session_row_counts_requests_tokens_and_boundaries(tmp_path):
    session, _ = scan_claude_transcript(
        _transcript(tmp_path), since=SINCE, resolve=lambda cwd: ("spacemate_chat_system", "git"),
    )

    assert session["kind"] == "claude_session"
    assert session["session_id"] == "abc-session"
    assert session["repo"] == "spacemate_chat_system"
    assert session["requests"] == 4
    assert session["user_prompts"] == 2
    assert session["clears"] == 1
    assert session["compactions"] == 1
    assert session["cache_read_tokens"] == 1200
    assert session["context_tokens_total"] == (10 + 1000) + (10 + 1000) + (5 + 200) + (5 + 300)
    assert session["peak_context_tokens"] == 1010


def test_segments_split_at_clear_and_compaction_with_context_at_boundary(tmp_path):
    _, segments = scan_claude_transcript(_transcript(tmp_path), since=SINCE)

    assert [s["boundary"] for s in segments] == ["clear", "compaction", "end"]
    assert [s["requests_in_segment"] for s in segments] == [2, 1, 1]
    assert [s["context_tokens_at_boundary"] for s in segments] == [1010, 205, 305]
    # Not observable from a transcript; only an explicit checkpoint supplies it.
    assert all(s["deferral_asked"] is None for s in segments)


def test_rows_never_carry_prompt_or_assistant_text(tmp_path):
    session, segments = scan_claude_transcript(_transcript(tmp_path), since=SINCE)

    blob = json.dumps([session, *segments])
    for planted in ("PLANTED_PROMPT_TEXT", "PLANTED_ASSISTANT_TEXT", "PLANTED_SUMMARY", "second task"):
        assert planted not in blob


def test_entries_after_until_are_ignored(tmp_path):
    until = datetime(2026, 11, 30, 10, 0, 1, 500000, tzinfo=timezone.utc)

    session, _ = scan_claude_transcript(_transcript(tmp_path), since=SINCE, until=until)

    assert session["requests"] == 1


def test_entries_before_window_are_ignored_and_empty_session_yields_none(tmp_path):
    path = _write(tmp_path, [_assistant("2025-06-01T00:00:00Z", "old", 1, 1, 1, 1)])

    assert scan_claude_transcript(path, since=SINCE) == (None, [])


def test_repo_comes_from_the_resolver_with_its_method(tmp_path):
    calls = []

    def fake_resolve(cwd):
        calls.append(cwd)
        return "spacemate_chat_system", "ancestor"

    session, segments = scan_claude_transcript(_transcript(tmp_path), since=SINCE, resolve=fake_resolve)

    assert calls == ["C:\\sachinynaik\\spacemate_chat_system"]
    assert (session["repo"], session["repo_resolved_by"], session["cwd_leaf"]) == (
        "spacemate_chat_system", "ancestor", "spacemate_chat_system",
    )
    assert all(s["repo"] == "spacemate_chat_system" for s in segments)


def test_unresolved_repo_is_empty_not_the_folder_name(tmp_path):
    session, _ = scan_claude_transcript(
        _transcript(tmp_path), since=SINCE, resolve=lambda cwd: (None, "unknown"),
    )

    assert (session["repo"], session["repo_resolved_by"]) == (None, "unknown")


def test_segments_carry_their_boundary_timestamp(tmp_path):
    _, segments = scan_claude_transcript(
        _transcript(tmp_path), since=SINCE, resolve=lambda cwd: (None, "unknown"),
    )

    assert [s["boundary_ts"] for s in segments] == [
        "2026-11-30T10:05:00+00:00", "2026-11-30T10:06:00+00:00", "2026-11-30T10:06:01+00:00",
    ]
