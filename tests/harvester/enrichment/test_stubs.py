from __future__ import annotations
from chips.harvester.enrichment.refactoring import RefactoringDetector
from chips.harvester.enrichment.joern import JoernAnalyzer
from chips.harvester.enrichment.defect import DefectPredictor

def test_refactoring_detector_returns_none():
    result = RefactoringDetector().detect("some diff content")
    assert result is None


def test_refactoring_detector_last_status_defaults_to_skipped():
    assert RefactoringDetector().last_status == "skipped"


def test_refactoring_detector_last_status_not_installed_for_nonempty_diff():
    detector = RefactoringDetector()
    detector.detect("some diff content")
    assert detector.last_status == "not_installed"


def test_refactoring_detector_last_status_skipped_for_empty_diff():
    detector = RefactoringDetector()
    detector.detect("")
    assert detector.last_status == "skipped"

def test_joern_analyzer_returns_empty_list():
    result = JoernAnalyzer().analyze(["src/auth.py"])
    assert result == []


def test_joern_analyzer_last_status_defaults_to_skipped():
    assert JoernAnalyzer().last_status == "skipped"


def test_joern_analyzer_last_status_not_installed_for_nonempty_input():
    analyzer = JoernAnalyzer()
    analyzer.analyze(["src/auth.py"])
    assert analyzer.last_status == "not_installed"

def test_defect_predictor_returns_stub_with_null_risk():
    result = DefectPredictor().predict("some diff", "fix bug")
    assert result["risk_score"] is None

def test_defect_predictor_returns_reason():
    result = DefectPredictor().predict("some diff", "fix bug")
    assert "insufficient_history" in result["reason"]


def test_defect_predictor_returns_zero_history_without_db_context():
    result = DefectPredictor().predict("some diff", "fix bug")
    assert result["history_count"] == 0
    assert result["matched_commits"] == []


def test_defect_predictor_last_status_defaults_to_skipped():
    assert DefectPredictor().last_status == "skipped"
