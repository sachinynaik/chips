from __future__ import annotations

from unittest.mock import MagicMock
from unittest.mock import patch

from chips.compiler.retrieval import (
    retrieve_cochanges,
    retrieve_file_signals,
    retrieve_related_tests,
)
from chips.harvester.storage import HarvesterReadStore


class _Store:
    def __init__(self) -> None:
        self.file_signal_calls: list[tuple[list[str], str | None]] = []
        self.cochange_calls: list[tuple[list[str], int, str | None]] = []
        self.test_cochange_calls: list[tuple[list[str], int, str | None]] = []

    def file_signals_for_paths(
        self,
        files: list[str],
        tenant_id: str | None = None,
    ) -> list[tuple[str, float | None, float | None, str | None, int | None, int | None, object]]:
        self.file_signal_calls.append((files, tenant_id))
        return [("src/auth.py", 0.8, 0.5, None, 2, 2, None)]

    def cochanges_for_files(
        self,
        files: list[str],
        limit: int = 10,
        tenant_id: str | None = None,
    ) -> list[tuple[str, str, int, object]]:
        self.cochange_calls.append((files, limit, tenant_id))
        return [("src/auth.py", "src/payments.py", 3, None)]

    def test_cochanges_for_files(
        self,
        files: list[str],
        limit: int = 10,
        tenant_id: str | None = None,
    ) -> list[tuple[str, str, int, object]]:
        self.test_cochange_calls.append((files, limit, tenant_id))
        return [("src/auth.py", "tests/test_login.py", 4, None)]

    def files_for_commit_sources(self, sources: list[str]) -> dict[str, list[str]]:
        return {}


def test_retrieve_file_signals_includes_cochange_entropy():
    conn = MagicMock()
    cursor = MagicMock()
    cursor.fetchall.return_value = [
        ("src/auth.py", 0.8, 0.5, None, 2, 2, None),
    ]
    conn.execute.return_value = cursor

    mocked_yield = {
        "score": 3.5,
        "mode": "raw",
        "calibrated": False,
        "inputs": {
            "complete": True,
            "present": ["churn_score", "cochange_entropy", "defect_history_count", "defect_density"],
            "missing": [],
        },
    }
    mocked_assay = {
        "purity": {"score": 1.0, "deterministic_fraction": 1.0, "dopants": []},
        "freshness": {
            "assayed_at": "2026-06-20T00:00:00+00:00",
            "code_version": None,
            "observed_changed_at": None,
            "complete": False,
            "missing": ["code_version"],
        },
        "source_kind": "git_history",
    }
    with patch("chips.compiler.retrieval.estimate_defect_density", return_value=(1.5, 1333)):
        with patch("chips.compiler.retrieval.compute_yield_score", return_value=mocked_yield):
            with patch("chips.compiler.retrieval.assay_signal", return_value=mocked_assay):
                result = retrieve_file_signals(conn, ["src/auth.py"])

    assert result == [
        {
            "file_path": "src/auth.py",
            "churn_score": 0.8,
            "cochange_entropy": 0.5,
            "generated_kind": None,
            "defect_history_count": 2,
            "defect_density": 1.5,
            "defect_density_basis_nloc": 1333,
            "yield_score": mocked_yield,
            "assay": mocked_assay,
            "fragility": 0.69,
            "fragility_inputs": {
                "complete": True,
                "present": ["churn_score", "cochange_entropy", "defect_history_count"],
                "missing": [],
            },
            "failure_count": 2,
            "last_changed_at": None,
        }
    ]


def test_retrieve_file_signals_uses_store_boundary_when_store_is_provided():
    store = _Store()

    assert isinstance(store, HarvesterReadStore)
    assert not hasattr(store, "append_git_commits")

    with patch("chips.compiler.retrieval.estimate_defect_density", return_value=(1.5, 1333)):
        result = retrieve_file_signals(store, ["src/auth.py"], tenant_id="tenant-1")

    assert result[0]["file_path"] == "src/auth.py"
    assert store.file_signal_calls == [(["src/auth.py"], "tenant-1")]


def test_retrieve_cochanges_uses_store_boundary_when_store_is_provided():
    store = _Store()

    result = retrieve_cochanges(store, ["src/auth.py"], limit=7, tenant_id="tenant-1")

    assert result == [
        {
            "file_a": "src/auth.py",
            "file_b": "src/payments.py",
            "frequency": 3,
            "last_seen_at": None,
        }
    ]
    assert store.cochange_calls == [(["src/auth.py"], 7, "tenant-1")]


def test_retrieve_related_tests_uses_only_safe_test_counterparts_in_stable_rank_order():
    store = _Store()
    store.test_cochanges_for_files = MagicMock(
        return_value=[
            ("src/auth.py", "tests/test_login.py", 4, None),
            ("tests/test_payment.py", "src/auth.py", 7, None),
            ("src/auth.py", "src/contest.py", 99, None),
            ("src/auth.py", "../tests/test_escape.py", 50, None),
            ("src/auth.py", "tests/test_login.py", 9, None),
            ("src/auth.py", "src/checkout_test.py", 8, None),
        ]
    )

    assert retrieve_related_tests(store, ["src/auth.py"], limit=3, tenant_id="tenant-1") == [
        "tests/test_login.py",
        "src/checkout_test.py",
        "tests/test_payment.py",
    ]
    store.test_cochanges_for_files.assert_called_once_with(
        ["src/auth.py"], limit=3, tenant_id="tenant-1"
    )


def test_retrieve_related_tests_does_not_guess_tests_without_selected_files():
    store = _Store()

    assert retrieve_related_tests(store, [], tenant_id="tenant-1") == []
    assert store.cochange_calls == []
