from __future__ import annotations
import subprocess
from unittest.mock import patch, MagicMock
from chips.harvester.enrichment.graphify import GraphifyEnricher

def _enr():
    return GraphifyEnricher(repo_path="/fake/repo")

def test_enrich_returns_community_context():
    with patch("chips.harvester.enrichment.graphify.run_killing_tree") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="auth community: token, session, login")
        result = _enr().enrich("auth")
    assert "auth" in result

def test_enrich_returns_none_when_graphify_not_found():
    with patch("chips.harvester.enrichment.graphify.run_killing_tree", side_effect=FileNotFoundError):
        result = _enr().enrich("auth")
    assert result is None

def test_enrich_returns_none_for_empty_output():
    with patch("chips.harvester.enrichment.graphify.run_killing_tree") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="   ")
        result = _enr().enrich("auth")
    assert result is None

def test_enrich_returns_none_for_general_scope():
    result = _enr().enrich("general")
    assert result is None


def test_last_status_defaults_to_skipped():
    assert _enr().last_status == "skipped"


def test_last_status_ok_when_context_is_returned():
    with patch("chips.harvester.enrichment.graphify.run_killing_tree") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="auth community")
        enr = _enr()
        enr.enrich("auth")
    assert enr.last_status == "ok"


def test_last_status_skipped_for_general_scope():
    enr = _enr()
    enr.enrich("general")
    assert enr.last_status == "skipped"


def test_last_status_not_installed_when_graphify_missing():
    enr = _enr()
    with patch("chips.harvester.enrichment.graphify.run_killing_tree", side_effect=FileNotFoundError):
        enr.enrich("auth")
    assert enr.last_status == "not_installed"


def test_last_status_failed_on_generic_error():
    enr = _enr()
    with patch("chips.harvester.enrichment.graphify.run_killing_tree", side_effect=RuntimeError("boom")):
        enr.enrich("auth")
    assert enr.last_status == "failed"


def test_a_graphify_timeout_runs_through_the_tree_killing_runner():
    # L18: subprocess.run(timeout=...) killed only graphify, not the tree it started.
    enr = _enr()
    with patch(
        "chips.harvester.enrichment.graphify.run_killing_tree",
        side_effect=subprocess.TimeoutExpired(["graphify"], 30),
    ) as runner:
        result = enr.enrich("auth")
    assert result is None
    assert runner.call_count == 1
    assert enr.last_status == "failed"
