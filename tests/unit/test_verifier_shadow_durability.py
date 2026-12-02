from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from chips.compiler.models import DecisionLogEntry
from chips.verifier.durability import AdverseEvent
from chips.verifier.verifier import Verifier

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _entry() -> DecisionLogEntry:
    return DecisionLogEntry(
        id=uuid4(),
        brief_id=uuid4(),
        feature_schema_version="v1",
        policy_version="p1",
        tenant_id="tenant-x",
        created_at=T0,
    )


def test_label_uses_durability_rule_and_returns_bad_when_adverse_event_exists():
    conn = MagicMock()
    brief_row = MagicMock()
    brief_row.fetchone.return_value = (T0, ["src/auth.py"])
    conn.execute.return_value = brief_row
    verifier = Verifier(conn, now_fn=lambda: T0 + timedelta(days=30))
    event = AdverseEvent(
        file_path="src/auth.py",
        occurred_at=T0 + timedelta(days=1),
        kind="revert",
        ref="sha123",
    )

    with patch("chips.verifier.verifier.adverse_events_for_files", return_value=[event]):
        result = verifier._label(_entry())

    assert result["status"] == "bad"
    assert result["reason"] == "reverted_or_hotfixed_within_window"
    assert result["evidence"][0]["ref"] == "sha123"


def test_label_returns_good_when_window_matured_and_no_adverse_events():
    conn = MagicMock()
    brief_row = MagicMock()
    brief_row.fetchone.return_value = (T0, ["src/auth.py"])
    conn.execute.return_value = brief_row
    verifier = Verifier(conn, now_fn=lambda: T0 + timedelta(days=30))

    with patch("chips.verifier.verifier.adverse_events_for_files", return_value=[]):
        result = verifier._label(_entry())

    assert result == {
        "status": "good",
        "reason": "stable_through_window",
        "window_days": 14,
    }


def test_label_returns_unknown_when_brief_has_no_outcome_files():
    conn = MagicMock()
    brief_row = MagicMock()
    brief_row.fetchone.return_value = (T0, [])
    conn.execute.return_value = brief_row
    verifier = Verifier(conn, now_fn=lambda: T0 + timedelta(days=30))

    result = verifier._label(_entry())

    assert result == {"status": "unknown", "reason": "no_outcome_files"}


@pytest.mark.parametrize("edited_files", ["src/auth.py", ["", "src/auth.py"], [1]])
def test_label_fails_closed_for_malformed_persisted_outcome_files(edited_files):
    conn = MagicMock()
    brief_row = MagicMock()
    brief_row.fetchone.return_value = (T0, edited_files)
    conn.execute.return_value = brief_row
    verifier = Verifier(conn, now_fn=lambda: T0 + timedelta(days=30))

    result = verifier._label(_entry())

    assert result == {"status": "unknown", "reason": "invalid_outcome_files"}


def test_label_fails_closed_for_malformed_persisted_brief_timestamp():
    conn = MagicMock()
    brief_row = MagicMock()
    brief_row.fetchone.return_value = ("2026-01-01", ["src/auth.py"])
    conn.execute.return_value = brief_row
    verifier = Verifier(conn, now_fn=lambda: T0 + timedelta(days=30))

    result = verifier._label(_entry())

    assert result == {"status": "unknown", "reason": "invalid_brief_timestamp"}


def test_label_fails_closed_for_a_naive_persisted_brief_timestamp():
    """A datetime without a UTC offset cannot be ordered against commit times."""
    conn = MagicMock()
    brief_row = MagicMock()
    brief_row.fetchone.return_value = (datetime(2026, 1, 1), ["src/auth.py"])
    conn.execute.return_value = brief_row
    verifier = Verifier(conn, now_fn=lambda: T0 + timedelta(days=30))

    result = verifier._label(_entry())

    assert result == {"status": "unknown", "reason": "invalid_brief_timestamp"}


def test_label_returns_unknown_when_brief_row_missing():
    conn = MagicMock()
    brief_row = MagicMock()
    brief_row.fetchone.return_value = None
    conn.execute.return_value = brief_row
    verifier = Verifier(conn, now_fn=lambda: T0 + timedelta(days=30))

    result = verifier._label(_entry())

    assert result == {"status": "unknown", "reason": "brief_not_found"}


# ── V2: provisional unknown labels are not persisted, so rows are relabelled ──

def _run_once_with(label: dict, brief_row, *, days_after: int):
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = brief_row
    verifier = Verifier(conn, now_fn=lambda: T0 + timedelta(days=days_after))
    verifier._repo = MagicMock(**{"set_verifier_outcome.return_value": True})
    with patch.object(Verifier, "_unlabeled", return_value=[_entry()]), patch.object(
        Verifier, "_label", return_value=label
    ):
        count = verifier.run_once(tenant_id="tenant-x")
    return count, verifier._repo.set_verifier_outcome


def test_immature_window_label_is_not_persisted():
    count, persist = _run_once_with(
        {"status": "unknown", "reason": "window_not_matured"}, (T0, ["src/a.py"]), days_after=3,
    )
    assert count == 0
    persist.assert_not_called()


def test_missing_outcome_files_stay_provisional_while_the_window_is_open():
    count, persist = _run_once_with(
        {"status": "unknown", "reason": "no_outcome_files"}, (T0, []), days_after=3,
    )
    assert count == 0
    persist.assert_not_called()


def test_missing_outcome_files_become_final_after_the_window():
    count, persist = _run_once_with(
        {"status": "unknown", "reason": "no_outcome_files"}, (T0, []), days_after=30,
    )
    assert count == 1
    persist.assert_called_once()


@pytest.mark.parametrize("label", [
    {"status": "good", "reason": "stable_through_window"},
    {"status": "unknown", "reason": "brief_not_found"},
    {"status": "unknown", "reason": "invalid_brief_timestamp"},
])
def test_final_labels_are_persisted(label):
    count, persist = _run_once_with(label, (T0, ["src/a.py"]), days_after=30)
    assert count == 1
    persist.assert_called_once()
