from __future__ import annotations

from dataclasses import dataclass

from psycopg import sql

from chips.compiler.decision_log_repository import DecisionLogRepository
from chips.verifier.verifier import Verifier


@dataclass
class _Cursor:
    rows: list[tuple[str]]

    def fetchall(self) -> list[tuple[str]]:
        return self.rows


class _Connection:
    def __init__(self, rows: list[tuple[str]]) -> None:
        self.rows = rows
        self.calls: list[tuple[object, tuple[object, ...]]] = []

    def execute(self, query: object, params: tuple[object, ...]) -> _Cursor:
        self.calls.append((query, params))
        return _Cursor(self.rows)


def test_unlabeled_uses_composed_tenant_sql_and_preserves_rows(monkeypatch) -> None:
    conn = _Connection(rows=[("first",), ("second",)])
    monkeypatch.setattr(
        DecisionLogRepository,
        "_row_to_entry",
        staticmethod(lambda row: {"raw": row}),
    )

    entries = Verifier(conn)._unlabeled(tenant_id="tenant-a")

    assert entries == [{"raw": ("first",)}, {"raw": ("second",)}]
    query, params = conn.calls[0]
    assert isinstance(query, sql.Composed)
    assert params == ("tenant-a",)
