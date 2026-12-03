from __future__ import annotations

from chips.compiler.fragility import fragility_inputs


def test_fragility_inputs_reports_complete_and_missing_provenance() -> None:
    assert fragility_inputs(0.4, 0.8, None) == {
        "complete": False,
        "present": ["churn_score", "cochange_entropy"],
        "missing": ["defect_history_count"],
    }


def test_fragility_inputs_reports_a_complete_signal_set() -> None:
    assert fragility_inputs(0.4, 0.8, 2) == {
        "complete": True,
        "present": ["churn_score", "cochange_entropy", "defect_history_count"],
        "missing": [],
    }
