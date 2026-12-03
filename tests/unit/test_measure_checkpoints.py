"""Fill hook-written checkpoint rows from transcript segments; never a silent zero."""
from __future__ import annotations

from chips.measure.checkpoints import fill_checkpoints


def _checkpoint(session_id: str, ts: str) -> dict:
    return {
        "kind": "checkpoint", "agent": "claude", "session_id": session_id, "repo": "spacemate_staec",
        "ts": ts, "context_tokens": None, "requests_since_clear": None,
        "deferral_asked": False, "brief_served": True,
    }


SEGMENTS = [
    {"kind": "claude_segment", "session_id": "s1", "segment_index": 0, "boundary": "clear",
     "boundary_ts": "2026-11-30T10:05:00+00:00", "requests_in_segment": 12,
     "context_tokens_at_boundary": 90_000},
    {"kind": "claude_segment", "session_id": "s1", "segment_index": 1, "boundary": "end",
     "boundary_ts": "2026-11-30T11:00:00+00:00", "requests_in_segment": 3,
     "context_tokens_at_boundary": 20_000},
]


def test_checkpoint_takes_the_first_boundary_at_or_after_its_time():
    filled, gaps = fill_checkpoints([_checkpoint("s1", "2026-11-30T10:04:30+00:00")], SEGMENTS)

    assert gaps == []
    assert (filled[0]["context_tokens"], filled[0]["requests_since_clear"]) == (90_000, 12)
    assert filled[0]["filled_from"] == "next_boundary"


def test_boundary_exactly_at_checkpoint_time_matches():
    filled, _ = fill_checkpoints([_checkpoint("s1", "2026-11-30T10:05:00+00:00")], SEGMENTS)

    assert filled[0]["requests_since_clear"] == 12


def test_later_checkpoint_maps_to_the_later_segment():
    filled, _ = fill_checkpoints([_checkpoint("s1", "2026-11-30T10:30:00+00:00")], SEGMENTS)

    assert (filled[0]["context_tokens"], filled[0]["requests_since_clear"]) == (20_000, 3)


def test_unmatched_checkpoint_is_a_gap_row_not_a_zero():
    rows = [_checkpoint("s1", "2026-11-30T12:00:00+00:00"), _checkpoint("unseen", "2026-11-30T10:00:00+00:00")]

    filled, gaps = fill_checkpoints(rows, SEGMENTS)

    assert all(r["context_tokens"] is None and r["requests_since_clear"] is None for r in filled)
    assert [(g["scope_id"], g["missing"]) for g in gaps] == [
        ("s1@2026-11-30T12:00:00+00:00", "checkpoint_context"),
        ("unseen@2026-11-30T10:00:00+00:00", "checkpoint_context"),
    ]
    assert all(g["reason"] for g in gaps)


def test_already_filled_values_are_kept():
    row = {**_checkpoint("s1", "2026-11-30T10:04:30+00:00"), "context_tokens": 5, "requests_since_clear": 1}

    filled, _ = fill_checkpoints([row], SEGMENTS)

    assert (filled[0]["context_tokens"], filled[0]["requests_since_clear"]) == (5, 1)
    assert filled[0]["filled_from"] == "hook"


def test_requests_after_checkpoint_count_the_deferral_turns():
    request_times = {"s1": [
        "2026-11-30T10:04:00+00:00", "2026-11-30T10:04:40+00:00",
        "2026-11-30T10:04:50+00:00", "2026-11-30T10:20:00+00:00",
    ]}

    filled, _ = fill_checkpoints(
        [_checkpoint("s1", "2026-11-30T10:04:30+00:00")], SEGMENTS, request_times=request_times,
    )

    assert filled[0]["requests_after_checkpoint"] == 2


def test_requests_after_checkpoint_is_null_without_request_times():
    filled, _ = fill_checkpoints([_checkpoint("s1", "2026-11-30T10:04:30+00:00")], SEGMENTS)

    assert filled[0]["requests_after_checkpoint"] is None


def test_scan_collects_request_times_without_persisting_them(tmp_path):
    from tests.unit.test_measure_claude import SINCE, _transcript
    from chips.measure.claude import scan_claude_transcript

    collected: list[str] = []
    session, segments = scan_claude_transcript(
        _transcript(tmp_path), since=SINCE, resolve=lambda cwd: (None, "unknown"),
        request_times=collected,
    )

    assert collected == [
        "2026-11-30T10:00:01+00:00", "2026-11-30T10:00:02+00:00",
        "2026-11-30T10:05:02+00:00", "2026-11-30T10:06:01+00:00",
    ]
    assert "request_times" not in session and all("request_times" not in s for s in segments)
