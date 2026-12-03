from __future__ import annotations

import pytest

from chips.compiler.models import RankedSignal, SoftContextItem
from chips.compiler.reranker import rerank


def test_rerank_returns_original_items_when_flashrank_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from chips.compiler import reranker

    signal = RankedSignal(
        item_id="mem:transaction-workflow",
        item_type="memory",
        score=0.8,
        signal_breakdown={"semantic": 0.8},
    )
    item = SoftContextItem(
        item_id="mem:transaction-workflow",
        category="memory",
        text="Prefer the transactional workflow.",
        score=0.8,
    )
    observed: list[dict[str, object]] = []

    monkeypatch.setattr(reranker, "_FLASHRANK_AVAILABLE", False)
    monkeypatch.setattr(reranker, "_ranker", None)
    monkeypatch.setattr(reranker, "observe_rerank", lambda **kwargs: observed.append(kwargs))

    reranked_signals, reranked_items = rerank("transaction workflow", [signal], [item])

    assert reranked_signals == [signal]
    assert reranked_items == [item]
    assert observed == [{"status": "unavailable"}]


def test_export_brief_history_fails_before_connecting_when_duckdb_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from chips.analytics import duckdb_export

    class UnexpectedDuckDBConnection:
        @staticmethod
        def connect(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("DuckDB connection must not be attempted")

    monkeypatch.setattr(duckdb_export, "_DUCKDB_AVAILABLE", False)
    monkeypatch.setattr(duckdb_export, "duckdb", UnexpectedDuckDBConnection)

    with pytest.raises(RuntimeError, match="^duckdb is not installed$"):
        duckdb_export.export_brief_history([], "briefs.duckdb")


def test_export_brief_history_fails_when_duckdb_module_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from chips.analytics import duckdb_export

    monkeypatch.setattr(duckdb_export, "_DUCKDB_AVAILABLE", True)
    monkeypatch.setattr(duckdb_export, "duckdb", None)

    with pytest.raises(RuntimeError, match="^duckdb is not installed$"):
        duckdb_export.export_brief_history([], "briefs.duckdb")
