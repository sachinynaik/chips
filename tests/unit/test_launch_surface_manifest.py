from __future__ import annotations

import json
from pathlib import Path

import pytest


_MANIFEST = Path(__file__).resolve().parents[2] / "docs" / "08_09_launch_surface_manifest.json"
_REPO_ROOT = _MANIFEST.parent.parent
_ALLOWED_STATUSES = {"implemented", "in_progress", "planned", "blocked", "deferred"}
_ALLOWED_FALLBACK_MODES = {"none", "stubbed", "shadow", "manual", "deferred_non_launch"}
_EXPECTED_AUTHORITIES = {
    "docs/08_09_usefulness_completion_goal.md",
    "docs/08_09_usefulness_readiness_audit.md",
    "docs/08_09_deferred_capability_trigger_log.md",
    "docs/08_08_launch_readiness_completion_plan.md",
    "docs/08_08_launch_readiness_execution_board.md",
    "docs/implementation_tracking.md",
    "docs/known_limitations.md",
    "docs/08_08_launch_readiness_plan_critique.md",
}
_EXPECTED_GATES = {"A", "B", "C", "D", "E", "F", "G", "H", "I"}
_EXPECTED_PROGRAMS = {"A", "B", "C", "D"}
_EXPECTED_ENDPOINTS = {
    "get_context_brief",
    "submit_brief_feedback",
    "get_source_health",
    "get_harvester_health",
    "get_constraints",
    "add_constraint",
    "retire_constraint",
    "supersede_constraint",
    "get_retire_suggestions",
    "review_retire_suggestion",
    "submit_hypotheses",
    "get_constraint_candidates",
    "review_constraint_candidate",
}
_EXPECTED_BUNDLE_COMPONENTS = {
    "deterministic_constraints",
    "shadow_verifier",
    "operator_review_queue",
    "audit_trail",
}
_EXPECTED_BUNDLE_ABSENCES = {"drc_gate", "signoff"}
_EXPECTED_TEST_TAXONOMY = {
    "contract_tests",
    "replay_invariance_tests",
    "failure_path_tests",
    "shadow_mode_tests",
    "operator_flow_acceptance_tests",
    "migration_schema_tests",
    "telemetry_contract_tests",
}


def _load_manifest() -> dict:
    return json.loads(_MANIFEST.read_text(encoding="utf-8"))


def _assert_repo_paths_exist(paths: list[str]) -> None:
    missing = [path for path in paths if not (_REPO_ROOT / path).exists()]
    assert not missing, f"manifest references missing proof artifacts: {missing}"


def test_launch_surface_manifest_exists_gate_is_not_vacuous():
    assert _MANIFEST.is_file(), (
        "docs/08_09_launch_surface_manifest.json missing -- launch readiness "
        "still lacks the single executable manifest required by the critique"
    )


def test_launch_surface_manifest_has_required_top_level_shape():
    manifest = _load_manifest()

    assert manifest["manifest_version"]
    assert manifest["generated_on"]
    assert set(manifest["authorities"]) >= _EXPECTED_AUTHORITIES
    _assert_repo_paths_exist(manifest["authorities"])
    assert set(manifest["launch_surface"]) == {
        "included_capabilities",
        "excluded_target_only",
        "launch_gates",
    }
    assert "capability_readiness_matrix" in manifest
    assert "endpoint_readiness_matrix" in manifest
    assert "test_taxonomy" in manifest
    assert "fallback_modes" in manifest
    assert "pre_gate_launch_safety_bundle" in manifest


def test_launch_surface_manifest_launch_gates_are_complete_and_proven():
    gates = _load_manifest()["launch_surface"]["launch_gates"]
    assert {gate["gate"] for gate in gates} == _EXPECTED_GATES
    for gate in gates:
        assert gate["status"] in _ALLOWED_STATUSES
        assert gate["proof_artifacts"], f"gate {gate['gate']} missing proof artifacts"
        _assert_repo_paths_exist(gate["proof_artifacts"])


def test_launch_surface_manifest_defers_auth_tenancy_from_usefulness_scope():
    gates = _load_manifest()["launch_surface"]["launch_gates"]
    auth_gate = next(gate for gate in gates if gate["gate"] == "E")

    assert auth_gate["status"] == "deferred"
    assert auth_gate["fallback_mode"] == "deferred_non_launch"


def test_launch_surface_manifest_capability_matrix_is_actionable():
    rows = _load_manifest()["capability_readiness_matrix"]
    assert rows, "capability readiness matrix cannot be empty"
    assert _EXPECTED_PROGRAMS <= {row["program"] for row in rows}
    for row in rows:
        assert row["status"] in _ALLOWED_STATUSES
        assert row["fallback_mode"] in _ALLOWED_FALLBACK_MODES
        assert row["implementation_artifacts"]
        assert "test_proof" in row
        assert "operator_proof" in row
        assert row["owner"], "matrix row missing owner"
        _assert_repo_paths_exist(row["implementation_artifacts"])
        _assert_repo_paths_exist([row["test_proof"]])


def test_launch_surface_manifest_endpoint_matrix_covers_core_launch_surface():
    rows = _load_manifest()["endpoint_readiness_matrix"]
    assert rows, "endpoint readiness matrix cannot be empty"
    assert _EXPECTED_ENDPOINTS <= {row["endpoint"] for row in rows}
    for row in rows:
        assert row["status"] in _ALLOWED_STATUSES
        assert row["fallback_mode"] in _ALLOWED_FALLBACK_MODES
        assert row["implementation_artifact"]
        assert row["launch_role"]
        _assert_repo_paths_exist([row["implementation_artifact"]])


def test_launch_surface_manifest_fallback_modes_are_declared_explicitly():
    fallback_modes = _load_manifest()["fallback_modes"]
    assert set(fallback_modes) == (_ALLOWED_FALLBACK_MODES - {"none"})
    for mode, payload in fallback_modes.items():
        assert payload["definition"]
        assert payload["allowed_for_launch"] in {True, False}


def test_launch_surface_manifest_test_taxonomy_is_declared_with_proof_anchors():
    taxonomy = _load_manifest()["test_taxonomy"]
    assert set(taxonomy) == _EXPECTED_TEST_TAXONOMY
    for payload in taxonomy.values():
        assert payload["definition"]
        assert payload["proof_artifacts"]
        _assert_repo_paths_exist(payload["proof_artifacts"])


def test_launch_surface_manifest_pre_gate_bundle_is_named_and_honest():
    bundle = _load_manifest()["pre_gate_launch_safety_bundle"]

    assert bundle["name"] == "pre_gate_launch_safety_bundle"
    assert bundle["status"] in _ALLOWED_STATUSES
    assert _EXPECTED_BUNDLE_COMPONENTS <= set(bundle["components"])
    assert _EXPECTED_BUNDLE_ABSENCES <= set(bundle["explicit_absences"])
    assert bundle["proof_artifacts"]
    _assert_repo_paths_exist(bundle["proof_artifacts"])


def test_launch_surface_manifest_surface_entry_ids_are_unique():
    launch_surface = _load_manifest()["launch_surface"]
    included_ids = [entry["id"] for entry in launch_surface["included_capabilities"]]
    excluded_ids = [entry["id"] for entry in launch_surface["excluded_target_only"]]
    all_ids = included_ids + excluded_ids

    assert len(all_ids) == len(set(all_ids)), "launch surface entry ids must be unique"


@pytest.mark.parametrize(
    "section",
    ["included_capabilities", "excluded_target_only"],
)
def test_launch_surface_manifest_surface_entries_use_declared_status_and_fallback(section: str):
    entries = _load_manifest()["launch_surface"][section]
    assert entries, f"{section} cannot be empty"
    for entry in entries:
        assert entry["status"] in _ALLOWED_STATUSES
        assert entry["fallback_mode"] in _ALLOWED_FALLBACK_MODES
        assert entry["proof_artifacts"]
        _assert_repo_paths_exist(entry["proof_artifacts"])
