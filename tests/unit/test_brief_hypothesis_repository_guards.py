"""V5: hypothesis replacement is tenant-scoped and never rewrites cited hypotheses."""
from __future__ import annotations

from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from chips.compiler.brief_hypothesis_repository import BriefHypothesisRepository


def _conn(*fetchone_results):
    conn = MagicMock()
    conn.execute.return_value.fetchone.side_effect = list(fetchone_results)
    return conn


def _statements(conn) -> list[str]:
    return [" ".join(str(call[0][0]).split()) for call in conn.execute.call_args_list]


def test_replace_refuses_a_brief_outside_the_callers_tenant():
    conn = _conn(None)  # ownership probe finds nothing
    with pytest.raises(ValueError, match="brief not found for tenant"):
        BriefHypothesisRepository(conn).replace_for_brief(
            brief_id=uuid4(), tenant_id="tenant-b", ranked_hypotheses=[],
        )
    assert not any(s.startswith("DELETE") for s in _statements(conn))
    conn.commit.assert_not_called()


def test_replace_refuses_when_an_outcome_already_cites_a_hypothesis():
    conn = _conn((1,), (1,))  # brief owned; a cited hypothesis exists
    with pytest.raises(ValueError, match="already cited by an outcome"):
        BriefHypothesisRepository(conn).replace_for_brief(
            brief_id=uuid4(), tenant_id="tenant-a", ranked_hypotheses=[],
        )
    assert not any(s.startswith("DELETE") for s in _statements(conn))


def test_replace_deletes_only_the_callers_tenant_rows():
    conn = _conn((1,), None)
    BriefHypothesisRepository(conn).replace_for_brief(
        brief_id=uuid4(), tenant_id="tenant-a", ranked_hypotheses=[],
    )
    deletes = [s for s in _statements(conn) if s.startswith("DELETE")]
    assert deletes == [
        "DELETE FROM cortex_brief_hypotheses WHERE brief_id = %s AND tenant_id IS NOT DISTINCT FROM %s"
    ]
    conn.commit.assert_called_once()
