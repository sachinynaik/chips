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


def test_brief_context_reads_only_the_decisions_tenant() -> None:
    # V11: the brief read had no tenant predicate.
    from types import SimpleNamespace
    from uuid import uuid4

    class _OneRow:
        def fetchone(self):
            return None

    calls: list[tuple[object, tuple[object, ...]]] = []

    class _Conn:
        def execute(self, query, params):
            calls.append((query, params))
            return _OneRow()

    entry = SimpleNamespace(brief_id=uuid4(), tenant_id="tenant-a")

    assert Verifier(_Conn())._brief_context(entry) is None  # type: ignore[arg-type]

    query, params = calls[0]
    # cortex_briefs.tenant_id is uuid; decision tenants may be any text (full run on fa068d6).
    assert "tenant_id::text IS NOT DISTINCT FROM %s" in str(query)
    assert params == (str(entry.brief_id), "tenant-a")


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
