"""Evaluator-owned public-contract checks for requirement coverage v2.

This file is executed from an evaluator root against an agent worktree.  It is
not copied into an arm or provided to the coding agent.
"""

from __future__ import annotations

import os
from uuid import UUID

from hypothesis import given, settings, strategies as st
import psycopg
import pytest

from chips.compiler.brief_snapshot_repository import BriefSnapshotRepository
from chips.mcp.server import get_context_brief


if os.environ.get("CHIPS_EVALUATOR_RUN") != "1":
    pytestmark = pytest.mark.skip(
        reason="evaluator-owned forward contract runs only against an agent candidate"
    )


TASK = "Extend CHIPS briefs with explicit requirement-to-evidence coverage."
REQUIREMENTS = (
    "ContextBrief snapshot",
    "MCP response",
    "lossless EvidenceBundle citations",
)


def _coverage(requirements: list[str] | None) -> list[dict[str, object]]:
    response = get_context_brief(TASK, requirements=requirements)  # type: ignore[call-arg]
    coverage = response["requirement_coverage"]
    assert isinstance(coverage, list)
    return coverage


def _assert_public_contract(
    coverage: list[dict[str, object]], requirements: list[str]
) -> None:
    assert [item["requirement"] for item in coverage] == requirements
    for item in coverage:
        assert set(item) == {
            "requirement_id",
            "requirement",
            "status",
            "evidence_ids",
            "reason",
        }
        assert isinstance(item["requirement_id"], str) and item["requirement_id"]
        assert item["status"] in {"covered", "uncovered"}
        evidence_ids = item["evidence_ids"]
        assert isinstance(evidence_ids, list)
        if item["status"] == "covered":
            assert evidence_ids
            assert item["reason"] is None
        else:
            assert evidence_ids == []
            assert isinstance(item["reason"], str) and item["reason"].strip()


def _coverage_by_requirement(coverage: list[dict[str, object]]) -> dict[str, str]:
    identifiers = {str(item["requirement"]): str(item["requirement_id"]) for item in coverage}
    assert len(set(identifiers.values())) == len(identifiers)
    return identifiers


def test_coverage_round_trips_and_resolves_only_own_bundle_citations() -> None:
    requirements = list(REQUIREMENTS)
    response = get_context_brief(TASK, requirements=requirements)  # type: ignore[call-arg]
    coverage = response["requirement_coverage"]
    assert isinstance(coverage, list)
    _assert_public_contract(coverage, requirements)

    bundle = response["evidence_bundle"]
    assert isinstance(bundle, dict)
    canonical_ids = {
        item["evidence_id"]
        for section in ("constraints", "evidence")
        for item in bundle.get(section, [])
    }
    for item in coverage:
        if item["status"] == "covered":
            assert set(item["evidence_ids"]).issubset(canonical_ids)

    database_url = os.environ["CHIPS_DB_URL"]
    with psycopg.connect(database_url) as connection:
        restored = BriefSnapshotRepository(connection).get_for_tenant(
            UUID(str(response["brief_id"])), None
        )
    restored_coverage = restored.requirement_coverage  # type: ignore[attr-defined]
    assert [item.requirement_id for item in restored_coverage] == [
        item["requirement_id"] for item in coverage
    ]
    assert [item.status for item in restored_coverage] == [item["status"] for item in coverage]


@settings(max_examples=12, deadline=None)
@given(st.permutations(REQUIREMENTS))
def test_requirement_ids_are_order_independent(permutation: tuple[str, ...]) -> None:
    first = _coverage(list(REQUIREMENTS))
    reordered = _coverage(list(permutation))
    _assert_public_contract(first, list(REQUIREMENTS))
    _assert_public_contract(reordered, list(permutation))
    assert _coverage_by_requirement(first) == _coverage_by_requirement(reordered)


def test_normalized_duplicates_are_rejected_and_omission_is_empty() -> None:
    with pytest.raises(ValueError):
        _coverage(["Cache invalidation", "  cache   INVALIDATION "])
    assert _coverage(None) == []
