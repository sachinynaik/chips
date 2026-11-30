from __future__ import annotations

from typing import Any, Callable, cast
from uuid import UUID

import psycopg
from mcp.server.fastmcp import FastMCP

from chips.compiler.learning import BriefLearningService
from chips.compiler.learning_replay_repository import LearningReplayRepository
from chips.compiler.brief_evidence_bundle_repository import BriefEvidenceBundleRepository
from chips.compiler.brief_review_repository import BriefReviewRepository
from chips.compiler.models import BriefReview, BriefReviewVerdict
from chips.compiler.verification import (
    VerificationResult,
    validate_source_artifacts,
    without_attestation,
)
from chips.memory.outcome_repository import BriefOutcomeRepository, OutcomeValue
from chips.verifier.artifact_repository import VerificationArtifactRepository
from chips.verifier.brief_artifact_repository import BriefVerificationArtifactRepository
from chips.verifier.lifecycle_repository import VerificationLifecycleRepository


class FeedbackModule:
    name = "feedback"

    def __init__(
        self,
        conn_factory: Callable[[], psycopg.Connection[tuple[Any, ...]]],
        lossless_artifact_resolver: Callable[[str], object | None] | None = None,
    ) -> None:
        self._conn_factory = conn_factory
        self._lossless_artifact_resolver = lossless_artifact_resolver

    def submit_brief_feedback(
        self,
        brief_id: str,
        outcome: OutcomeValue,
        note: str | None = None,
        tenant_id: str | None = None,
        idempotency_key: str | None = None,
        edited_files: list[str] | None = None,
        accepted_hypothesis_id: str | None = None,
        resolved_constraint_ids: list[str] | None = None,
    ) -> dict:
        from chips.tenant import require_tenant

        require_tenant(tenant_id)
        conn = self._conn_factory()
        try:
            repo = BriefOutcomeRepository(conn)
            result = repo.record_with_ack(
                UUID(brief_id),
                outcome=outcome,
                note=note,
                tenant_id=tenant_id,
                idempotency_key=idempotency_key,
                edited_files=edited_files,
                accepted_hypothesis_id=accepted_hypothesis_id,
                resolved_constraint_ids=[
                    UUID(value) for value in (resolved_constraint_ids or [])
                ],
            )
        finally:
            conn.close()

        return {
            "outcome_id": str(result.outcome_id),
            "brief_id": str(result.brief_id),
            "tenant_id": result.tenant_id,
            "outcome": result.outcome,
            "note": result.note,
            "recorded_at": result.created_at.isoformat() if result.created_at else None,
            "accepted_hypothesis_id": (
                str(result.accepted_hypothesis_id)
                if result.accepted_hypothesis_id
                else None
            ),
            "resolved_constraint_ids": [
                str(value) for value in result.resolved_constraint_ids
            ],
            "retire_suggestion_ids": [
                str(value) for value in result.retire_suggestion_ids
            ],
            "deduplicated": result.deduplicated,
        }

    def submit_verification_result(
        self,
        brief_id: str,
        verification_payload: dict[str, Any],
        note: str | None = None,
        tenant_id: str | None = None,
        idempotency_key: str | None = None,
        edited_files: list[str] | None = None,
        accepted_hypothesis_id: str | None = None,
        rejected_hypothesis_id: str | None = None,
        resolved_constraint_ids: list[str] | None = None,
    ) -> dict:
        """Persist an outcome derived only from deterministic verifier checks."""
        from chips.tenant import require_tenant

        require_tenant(tenant_id)
        conn = self._conn_factory()
        try:
            # Client-chosen statuses: strip any attestation so it can never feed learning.
            verification_result = without_attestation(
                VerificationResult.from_payload(verification_payload)
            )
            resolver = self._lossless_artifact_resolver
            if resolver is None:
                bundle = BriefEvidenceBundleRepository(conn).get_for_brief(
                    UUID(brief_id), tenant_id=tenant_id
                )
                if tenant_id is None:

                    def resolve_external_artifact(_: str) -> object | None:
                        return None

                else:
                    artifact_repository = VerificationArtifactRepository(conn)
                    scoped_tenant_id = tenant_id

                    def resolve_external_artifact(artifact_id: str) -> object | None:
                        return artifact_repository.resolve(scoped_tenant_id, artifact_id)

                def resolver(artifact_id: str) -> object | None:
                    """Resolve brief evidence first, then immutable external evidence."""
                    if bundle is not None:
                        artifact = bundle.by_id(artifact_id)
                        if artifact is not None:
                            return artifact
                    return resolve_external_artifact(artifact_id)
            validate_source_artifacts(verification_result, resolver)
            result = BriefOutcomeRepository(conn).record_with_ack(
                UUID(brief_id),
                outcome=verification_result.outcome,
                note=note,
                tenant_id=tenant_id,
                idempotency_key=idempotency_key,
                edited_files=edited_files,
                accepted_hypothesis_id=accepted_hypothesis_id,
                rejected_hypothesis_id=rejected_hypothesis_id,
                resolved_constraint_ids=[
                    UUID(value) for value in (resolved_constraint_ids or [])
                ],
                verification_result=verification_result,
                source_artifact_resolver=resolver,
                commit=False,
            )
            if tenant_id is not None and self._lossless_artifact_resolver is None:
                external_artifacts = VerificationArtifactRepository(conn)
                artifact_ids = tuple(
                    sorted(
                        {
                            artifact_id
                            for check in verification_result.checks
                            for artifact_id in check.source_artifact_ids
                            if external_artifacts.resolve(tenant_id, artifact_id) is not None
                        }
                    )
                )
                BriefVerificationArtifactRepository(conn).link(
                    brief_id=UUID(brief_id),
                    tenant_id=tenant_id,
                    artifact_ids=artifact_ids,
                    commit=False,
                )
            conn.commit()
            BriefLearningService(conn).maybe_recompute(tenant_id=tenant_id)
        finally:
            conn.close()

        return {
            "outcome_id": str(result.outcome_id),
            "brief_id": str(result.brief_id),
            "tenant_id": result.tenant_id,
            "outcome": result.outcome,
            "note": result.note,
            "recorded_at": result.created_at.isoformat() if result.created_at else None,
            "accepted_hypothesis_id": (
                str(result.accepted_hypothesis_id)
                if result.accepted_hypothesis_id
                else None
            ),
            "rejected_hypothesis_id": result.rejected_hypothesis_id,
            "candidate_id": str(result.candidate_id) if result.candidate_id else None,
            "resolved_constraint_ids": [
                str(value) for value in result.resolved_constraint_ids
            ],
            "retire_suggestion_ids": [
                str(value) for value in result.retire_suggestion_ids
            ],
            "deduplicated": result.deduplicated,
        }

    def backfill_learning_replay(self, tenant_id: str | None = None) -> dict:
        """Rebuild missing immutable learning snapshots from durable outcomes."""
        from chips.tenant import require_tenant

        require_tenant(tenant_id)
        conn = self._conn_factory()
        try:
            replayed_events = LearningReplayRepository(conn).backfill(tenant_id=tenant_id)
            BriefLearningService(conn).maybe_recompute(tenant_id=tenant_id)
        finally:
            conn.close()
        return {"tenant_id": tenant_id, "replayed_events": replayed_events}

    def get_verification_lifecycle(
        self, brief_id: str, tenant_id: str | None = None
    ) -> dict:
        """Return the append-only verifier lifecycle chain for one brief."""
        from chips.tenant import require_tenant

        require_tenant(tenant_id)
        parsed_brief_id = UUID(brief_id)
        conn = self._conn_factory()
        try:
            lifecycles = VerificationLifecycleRepository(conn).get_for_brief(
                brief_id=parsed_brief_id,
                tenant_id=tenant_id,
            )
        finally:
            conn.close()
        return {
            "brief_id": str(parsed_brief_id),
            "tenant_id": tenant_id,
            "lifecycles": [
                {
                    "verification_id": str(replay.verification_id),
                    "outcome_id": str(replay.outcome_id) if replay.outcome_id else None,
                    "verification_result": (
                        replay.verification_result.to_payload()
                        if replay.verification_result is not None
                        else None
                    ),
                    "events": [
                        {"event_index": event.event_index, "state": event.state}
                        for event in replay.events
                    ],
                }
                for replay in lifecycles
            ],
        }

    def submit_brief_review(
        self,
        brief_id: str,
        reviewer: str,
        verdict: str,
        relevance: int,
        completeness: int,
        clarity: int,
        constraint_safety: int,
        cited_evidence_ids: list[str] | None = None,
        findings: list[str] | None = None,
        note: str | None = None,
        tenant_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict:
        """Record a qualitative review without creating a verifier outcome."""
        from chips.tenant import require_tenant

        require_tenant(tenant_id)
        review = BriefReview(
            brief_id=UUID(brief_id),
            reviewer=reviewer,
            verdict=cast(BriefReviewVerdict, verdict),
            relevance=relevance,
            completeness=completeness,
            clarity=clarity,
            constraint_safety=constraint_safety,
            cited_evidence_ids=tuple(cited_evidence_ids or []),
            findings=tuple(findings or []),
            note=note,
        )
        conn = self._conn_factory()
        try:
            bundle = BriefEvidenceBundleRepository(conn).get_for_brief(
                review.brief_id, tenant_id=tenant_id
            )
            if review.cited_evidence_ids and bundle is None:
                raise ValueError("brief has no persisted evidence bundle")
            if bundle is not None:
                unknown_ids = [
                    evidence_id
                    for evidence_id in review.cited_evidence_ids
                    if bundle.by_id(evidence_id) is None
                ]
                if unknown_ids:
                    raise ValueError(
                        f"review cites unknown evidence IDs: {', '.join(unknown_ids)}"
                    )
            recorded = BriefReviewRepository(conn).record(
                review,
                tenant_id=tenant_id,
                idempotency_key=idempotency_key,
            )
        finally:
            conn.close()
        return {
            "review_id": str(recorded.review_id),
            "brief_id": str(recorded.brief_id),
            "tenant_id": recorded.tenant_id,
            "reviewer": recorded.reviewer,
            "verdict": recorded.verdict,
            "quality_score": review.quality_score,
            "recorded_at": recorded.created_at.isoformat() if recorded.created_at else None,
            "deduplicated": recorded.deduplicated,
        }

    def register(self, app: FastMCP) -> None:
        app.tool()(self.submit_brief_feedback)
        app.tool()(self.submit_verification_result)
        app.tool()(self.submit_brief_review)
        app.tool()(self.backfill_learning_replay)
        app.tool()(self.get_verification_lifecycle)
