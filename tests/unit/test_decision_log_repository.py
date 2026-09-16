from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import uuid4

from psycopg import sql

from chips.compiler.decision_log_repository import DecisionLogRepository


class _Result:
    def __init__(self, *, row=None, rows=None, rowcount: int = 0) -> None:
        self._row = row
        self._rows = rows or []
        self.rowcount = rowcount

    def fetchone(self):
        return self._row

    def fetchall(self):
        return self._rows


class _Connection:
    def __init__(self, result: _Result) -> None:
        self.result = result
        self.calls: list[tuple[object, tuple[object, ...]]] = []

    def execute(self, query, params=()):
        self.calls.append((query, tuple(params)))
        return self.result

    def commit(self) -> None:
        pass


def _row():
    return (
        uuid4(), uuid4(), "tenant-a", "scope", "v1", {}, {}, 1.0, "policy-v1",
        [], 10, None, None, None, None, datetime.now(UTC),
    )


def test_get_uses_composed_sql_and_preserves_tenant_parameter_order() -> None:
    decision_id = uuid4()
    connection = _Connection(_Result(row=_row()))

    DecisionLogRepository(connection).get(decision_id, tenant_id="tenant-a")

    query, params = connection.calls[0]
    assert isinstance(query, sql.Composed)
    assert params == (str(decision_id), "tenant-a")


def test_for_brief_uses_composed_sql_with_stable_ordering_and_parameters() -> None:
    brief_id = uuid4()
    connection = _Connection(_Result(rows=[_row()]))

    DecisionLogRepository(connection).for_brief(brief_id, tenant_id="tenant-a")

    query, params = connection.calls[0]
    assert isinstance(query, sql.Composed)
    assert "ORDER BY created_at ASC, id ASC" in str(query)
    assert params == (str(brief_id), "tenant-a")


def test_set_verifier_outcome_uses_composed_sql_and_jsonb_payload() -> None:
    decision_id = uuid4()
    outcome = {"status": "passed"}
    connection = _Connection(_Result(rowcount=1))

    assert DecisionLogRepository(connection).set_verifier_outcome(
        decision_id, outcome, tenant_id="tenant-a"
    )

    query, params = connection.calls[0]
    assert isinstance(query, sql.Composed)
    assert "verifier_outcome IS NULL" in str(query)
    assert params == (json.dumps(outcome), str(decision_id), "tenant-a")


def test_set_verifier_outcome_does_not_report_overwrite_as_a_success() -> None:
    connection = _Connection(_Result(rowcount=0))

    updated = DecisionLogRepository(connection).set_verifier_outcome(
        uuid4(), {"status": "good"}
    )

    assert updated is False
