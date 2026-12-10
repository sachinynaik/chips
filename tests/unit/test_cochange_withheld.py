"""R4: co-change pairs withheld from a tenant are marked, not passed off as "none"."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from chips.compiler.ranker import rank_signals
from chips.mcp.tools.diffs import get_diffs_for_scope
from chips.mcp.tools.git import get_recent_commits

_TENANT = "6a1e3c2b-8d4f-4e5a-9b7c-0d1e2f3a4b5c"
_DT = datetime(2026, 5, 1, tzinfo=timezone.utc)
_COMMIT_ROW = ("sha1", "Alice", _DT, "fix auth", ["src/auth/service.py"])
_PAIR_ROW = ("src/auth/service.py", "src/auth/tokens.py", 4)


def _conn(*batches):
    conn = MagicMock()
    cursors = []
    for batch in batches:
        cursor = MagicMock()
        cursor.fetchall.return_value = batch
        cursors.append(cursor)
    conn.execute.side_effect = cursors
    return conn


def test_diffs_tells_a_tenant_its_pairs_are_withheld():
    # 567600a returned `cochange_pairs: []` to a tenant, the same value as a
    # file that genuinely has no co-change partners.
    [commit] = get_diffs_for_scope(_conn([_COMMIT_ROW]), tenant_id=_TENANT)["commits"]
    assert commit["cochange_pairs"] == []
    assert commit["cochange_pairs_withheld"] is True


def test_diffs_marks_an_untenanted_callers_pairs_as_read():
    [commit] = get_diffs_for_scope(_conn([_COMMIT_ROW], [_PAIR_ROW]))["commits"]
    assert len(commit["cochange_pairs"]) == 1
    assert commit["cochange_pairs_withheld"] is False


def test_recent_commits_tells_a_tenant_its_pairs_are_withheld():
    [commit] = get_recent_commits(_conn([_COMMIT_ROW]), limit=5, tenant_id=_TENANT)
    assert commit["cochange_pairs"] == []
    assert commit["cochange_pairs_withheld"] is True


def test_recent_commits_marks_an_untenanted_callers_pairs_as_read():
    [commit] = get_recent_commits(_conn([_COMMIT_ROW], [_PAIR_ROW]), limit=5)
    assert commit["cochange_pairs_withheld"] is False


def _diff(*, withheld: bool) -> dict:
    return {
        "sha": "abc",
        "author": "dev",
        "message": "m",
        "committed_at": (datetime.now(timezone.utc) - timedelta(days=3)).isoformat(),
        "files_changed": ["src/auth/service.py"],
        "cochange_pairs": [],
        "cochange_pairs_withheld": withheld,
    }


def test_the_ranker_records_a_withheld_count_as_unknown_not_zero():
    [signal] = rank_signals([], [], diffs=[_diff(withheld=True)])
    assert signal.signal_breakdown["cochange_count"] is None
    assert signal.signal_breakdown["cochange_withheld"] is True


def test_a_withheld_count_does_not_change_the_score():
    # Pinned on purpose: whether to re-weight a withheld diff is a ranking-policy
    # decision, not part of this fix. A change here must be deliberate.
    [withheld] = rank_signals([], [], diffs=[_diff(withheld=True)])
    [measured_zero] = rank_signals([], [], diffs=[_diff(withheld=False)])
    assert withheld.score == measured_zero.score
    assert measured_zero.signal_breakdown["cochange_count"] == 0
    assert "cochange_withheld" not in measured_zero.signal_breakdown
