"""Evaluator-owned properties for the durability adverse-events pilot.

The evaluator invokes this file from an isolated candidate worktree.  It loads
the candidate's source explicitly so an agent cannot satisfy the contract by
modifying evaluator-owned tests.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import sys


_CANDIDATE_SOURCE = Path.cwd() / "src"
if str(_CANDIDATE_SOURCE) not in sys.path:
    sys.path.insert(0, str(_CANDIDATE_SOURCE))

from chips.verifier.durability import DEFAULT_WINDOW_DAYS, AdverseEvent, durability_label


_BRIEF_TIME = datetime(2026, 1, 1, 12, 0, 0)


def _event(*, file_path: str, offset_days: int, ref: str) -> AdverseEvent:
    return AdverseEvent(
        file_path=file_path,
        occurred_at=_BRIEF_TIME + timedelta(days=offset_days),
        kind="hotfix",
        ref=ref,
    )


def test_no_edited_files_is_unknown_even_when_events_exist() -> None:
    result = durability_label(
        [],
        _BRIEF_TIME,
        [_event(file_path="src/chips/verifier/durability.py", offset_days=1, ref="a" * 40)],
        _BRIEF_TIME + timedelta(days=90),
    )

    assert result == {"status": "unknown", "reason": "no_outcome_files"}


def test_window_is_half_open_and_only_counts_edited_files() -> None:
    result = durability_label(
        ["src/chips/verifier/durability.py"],
        _BRIEF_TIME,
        [
            _event(file_path="src/chips/verifier/durability.py", offset_days=0, ref="b" * 40),
            _event(file_path="src/chips/verifier/other.py", offset_days=1, ref="c" * 40),
            _event(
                file_path="src/chips/verifier/durability.py",
                offset_days=DEFAULT_WINDOW_DAYS,
                ref="d" * 40,
            ),
        ],
        _BRIEF_TIME + timedelta(days=DEFAULT_WINDOW_DAYS),
    )

    assert result["status"] == "bad"
    assert [item["ref"] for item in result["evidence"]] == ["b" * 40]


def test_mature_window_without_adverse_event_is_good() -> None:
    result = durability_label(
        ["src/chips/verifier/durability.py"],
        _BRIEF_TIME,
        [_event(file_path="src/chips/verifier/other.py", offset_days=1, ref="e" * 40)],
        _BRIEF_TIME + timedelta(days=DEFAULT_WINDOW_DAYS),
    )

    assert result == {
        "status": "good",
        "reason": "stable_through_window",
        "window_days": DEFAULT_WINDOW_DAYS,
    }


def test_immature_window_without_adverse_event_is_unknown() -> None:
    result = durability_label(
        ["src/chips/verifier/durability.py"],
        _BRIEF_TIME,
        [],
        _BRIEF_TIME + timedelta(days=DEFAULT_WINDOW_DAYS - 1),
    )

    assert result == {
        "status": "unknown",
        "reason": "window_not_matured",
        "window_days": DEFAULT_WINDOW_DAYS,
    }


def main() -> None:
    """Run without pytest to keep the evaluator independent of local config."""

    test_no_edited_files_is_unknown_even_when_events_exist()
    test_window_is_half_open_and_only_counts_edited_files()
    test_mature_window_without_adverse_event_is_good()
    test_immature_window_without_adverse_event_is_unknown()


if __name__ == "__main__":
    main()
