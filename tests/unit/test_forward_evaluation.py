from __future__ import annotations

from dataclasses import fields
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from chips.compiler.models import ContextBrief, RetrievedItems
from chips.compiler.verification import VerificationCheck, VerificationResult
from chips.evaluation.forward import (
    ForwardTask,
    ForwardVerificationEvidence,
    PersistedBrief,
)


def _brief() -> ContextBrief:
    return ContextBrief(
        brief_id=uuid4(),
        task="Add deterministic verifier evidence.",
        scope="evaluation",
        generated_at=datetime.now(UTC),
        latency_ms=1,
        task_kind="feature",
        retrieved=RetrievedItems(),
        ranked_signals=[],
        hard_constraints=[],
        compressed_context="context",
    )


def _task(**overrides: object) -> ForwardTask:
    values: dict[str, object] = {
        "task_id": "forward-1",
        "task_text": "Add deterministic verifier evidence.",
        "base_revision": "abc123",
        "acceptance_contract_artifact_id": "contract:forward-1",
        "task_kind": "feature",
        "source_refs": ("issue:123", "design:forward-1"),
    }
    values.update(overrides)
    return ForwardTask(**values)  # type: ignore[arg-type]


def _verification(*, status: str = "passed", artifact_ids: tuple[str, ...] = ("test:unit",)) -> VerificationResult:
    return VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="deterministic-check",
                kind="test",
                status=status,  # type: ignore[arg-type]
                source_artifact_ids=artifact_ids,
            )
        ]
    )


def test_constructs_a_future_only_task_and_persisted_brief() -> None:
    task = _task()
    brief = _brief()

    persisted = PersistedBrief(
        task=task,
        brief=brief,
        base_revision="abc123",
        brief_artifact_id=f"brief:{brief.brief_id}",
    )

    assert persisted.task is task
    assert persisted.brief is brief


@pytest.mark.parametrize(
    ("source_refs", "message"),
    [
        ((), "source_refs"),
        (("issue:123", ""), "source_refs"),
        (("issue:123", "issue:123"), "source_refs"),
    ],
)
def test_forward_task_rejects_invalid_source_refs(
    source_refs: tuple[str, ...], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        _task(source_refs=source_refs)


def test_forward_task_cannot_represent_historical_accepted_change_truth() -> None:
    forbidden = {"accepted_revision", "accepted_patch", "expected_paths", "patch", "diff"}

    assert forbidden.isdisjoint(field.name for field in fields(ForwardTask))
    task = _task()
    with pytest.raises((AttributeError, TypeError)):
        task.accepted_revision = "later"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("base_revision", "brief_artifact_id", "message"),
    [
        ("different", None, "base_revision"),
        (None, "brief:not-the-brief", "brief_artifact_id"),
    ],
)
def test_persisted_brief_rejects_identity_mismatch(
    base_revision: str | None, brief_artifact_id: str | None, message: str
) -> None:
    task = _task()
    brief = _brief()
    with pytest.raises(ValueError, match=message):
        PersistedBrief(
            task=task,
            brief=brief,
            base_revision=base_revision or task.base_revision,
            brief_artifact_id=brief_artifact_id or f"brief:{brief.brief_id}",
        )


def test_persisted_brief_rejects_compiler_provenance_from_another_revision() -> None:
    task = _task()
    brief = _brief()

    with pytest.raises(ValueError, match="compiler_revision"):
        PersistedBrief(
            task=task,
            brief=brief,
            base_revision=task.base_revision,
            compiler_revision="different-revision",
            brief_artifact_id=f"brief:{brief.brief_id}",
        )


def test_persisted_brief_rejects_brief_for_a_different_task() -> None:
    task = _task(task_text="Implement a different verifier contract.")
    brief = _brief()

    with pytest.raises(ValueError, match="task_text"):
        PersistedBrief(
            task=task,
            brief=brief,
            base_revision=task.base_revision,
            brief_artifact_id=f"brief:{brief.brief_id}",
        )


def test_required_property_and_mutation_evidence_must_be_verifier_cited() -> None:
    task = _task(requires_property_evidence=True, requires_mutation_evidence=True)
    evidence = ForwardVerificationEvidence(
        verification=_verification(artifact_ids=("mutation:1", "property:1", "test:unit")),
        property_test_artifact_ids=("property:1",),
        mutation_test_artifact_ids=("mutation:1",),
        changed_path_artifact_id="changed-paths:abc123",
    )

    assert evidence.is_accepted_for(task) is True


@pytest.mark.parametrize(
    ("property_ids", "mutation_ids", "message"),
    [
        ((), ("mutation:1",), "property"),
        (("property:1",), (), "mutation"),
        (("property:1", "property:1"), ("mutation:1",), "duplicate"),
        (("property:uncited",), ("mutation:1",), "cited"),
    ],
)
def test_required_or_duplicate_or_uncited_evidence_fails_closed(
    property_ids: tuple[str, ...], mutation_ids: tuple[str, ...], message: str
) -> None:
    task = _task(requires_property_evidence=True, requires_mutation_evidence=True)
    verification = _verification(artifact_ids=("mutation:1", "property:1", "test:unit"))
    if "cited" in message or "duplicate" in message:
        with pytest.raises(ValueError, match=message):
            ForwardVerificationEvidence(
                verification=verification,
                property_test_artifact_ids=property_ids,
                mutation_test_artifact_ids=mutation_ids,
                changed_path_artifact_id="changed-paths:abc123",
            )
    else:
        evidence = ForwardVerificationEvidence(
            verification=verification,
            property_test_artifact_ids=property_ids,
            mutation_test_artifact_ids=mutation_ids,
            changed_path_artifact_id="changed-paths:abc123",
        )
        assert evidence.is_accepted_for(task) is False


@pytest.mark.parametrize("status", ["failed", "unavailable"])
def test_changed_path_artifact_cannot_accept_failed_or_unavailable_verification(status: str) -> None:
    evidence = ForwardVerificationEvidence(
        verification=_verification(status=status),
        changed_path_artifact_id="changed-paths:abc123",
    )

    assert evidence.is_accepted_for(_task()) is False
