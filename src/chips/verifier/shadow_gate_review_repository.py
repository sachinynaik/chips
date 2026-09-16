"""Append-only human reference labels for shadow-only gate evaluation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from uuid import UUID

import psycopg

from chips.verifier.shadow_gate_metrics import ShadowGateAdjudication


@dataclass(frozen=True, slots=True)
class ShadowGateReview:
    decision_id: UUID
    reviewer: str
    reference_outcome: str
    evidence_artifact_ids: tuple[str, ...]
    note: str | None = None

    def __post_init__(self) -> None:
        if not self.reviewer.strip():
            raise ValueError("reviewer must not be blank")
        if self.reference_outcome not in {"good", "bad"}:
            raise ValueError("reference_outcome must be 'good' or 'bad'")
        if not self.evidence_artifact_ids:
            raise ValueError("evidence_artifact_ids must not be empty")
        if any(not artifact_id.strip() for artifact_id in self.evidence_artifact_ids):
            raise ValueError("evidence_artifact_ids must not contain blank values")
        if len(set(self.evidence_artifact_ids)) != len(self.evidence_artifact_ids):
            raise ValueError("evidence_artifact_ids must be unique")


class ShadowGateReviewRepository:
    """Stores human adjudications without allowing them to mutate verifier truth."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def record(self, review: ShadowGateReview, *, tenant_id: str) -> UUID:
        evidence_count = self._conn.execute(
            """
            SELECT COUNT(DISTINCT artifact.artifact_id)
            FROM cortex_verification_artifacts artifact
            JOIN cortex_brief_verification_artifacts brief_artifact
              ON brief_artifact.tenant_id = artifact.tenant_id
             AND brief_artifact.artifact_id = artifact.artifact_id
            JOIN cortex_decision_log decision
              ON decision.brief_id = brief_artifact.brief_id
             AND decision.tenant_id = brief_artifact.tenant_id
            WHERE decision.id = %s
              AND artifact.tenant_id = %s
              AND artifact.artifact_id = ANY(%s::text[])
            """,
            (str(review.decision_id), tenant_id, list(review.evidence_artifact_ids)),
        ).fetchone()
        if evidence_count is None or int(evidence_count[0]) != len(review.evidence_artifact_ids):
            raise ValueError("review evidence is unresolved or unrelated to the decision brief")
        row = self._conn.execute(
            """
            INSERT INTO cortex_shadow_gate_reviews (
                decision_id, tenant_id, reviewer, reference_outcome,
                evidence_artifact_ids, note
            )
            SELECT %s, %s, %s, %s, %s::jsonb, %s
            FROM cortex_decision_log
            WHERE id = %s
              AND tenant_id = %s
              AND verifier_outcome IS NOT NULL
            ON CONFLICT (tenant_id, decision_id, reviewer) DO NOTHING
            RETURNING id
            """,
            (
                str(review.decision_id),
                tenant_id,
                review.reviewer,
                review.reference_outcome,
                json.dumps(list(review.evidence_artifact_ids)),
                review.note,
                str(review.decision_id),
                tenant_id,
            ),
        ).fetchone()
        if row is None:
            existing = self._conn.execute(
                """
                SELECT id, reference_outcome, evidence_artifact_ids, note
                FROM cortex_shadow_gate_reviews
                WHERE tenant_id = %s AND decision_id = %s AND reviewer = %s
                """,
                (tenant_id, str(review.decision_id), review.reviewer),
            ).fetchone()
            if existing is None:
                raise ValueError("shadow gate decision is missing, unlabelled, or outside tenant scope")
            existing_id, reference_outcome, evidence_artifact_ids, note = existing
            if (
                reference_outcome != review.reference_outcome
                or evidence_artifact_ids != list(review.evidence_artifact_ids)
                or note != review.note
            ):
                raise ValueError("shadow gate review is immutable for this reviewer and decision")
            self._conn.commit()
            return UUID(str(existing_id))
        self._conn.commit()
        return UUID(str(row[0]))

    def adjudications(self, *, tenant_id: str) -> list[ShadowGateAdjudication]:
        """Return immutable verifier labels joined to human reference labels."""
        rows = self._conn.execute(
            """
            SELECT review.decision_id, decision.verifier_outcome->>'status',
                   review.reference_outcome
            FROM cortex_shadow_gate_reviews review
            JOIN cortex_decision_log decision ON decision.id = review.decision_id
            WHERE review.tenant_id = %s AND decision.tenant_id = %s
            ORDER BY review.created_at ASC, review.id ASC
            """,
            (tenant_id, tenant_id),
        ).fetchall()
        result: list[ShadowGateAdjudication] = []
        for decision_id, verifier_outcome, reference_outcome in rows:
            if verifier_outcome not in {"good", "bad", "unknown"}:
                raise ValueError("stored shadow verifier outcome is not canonical")
            if reference_outcome not in {"good", "bad"}:
                raise ValueError("stored shadow reference outcome is not canonical")
            result.append(
                ShadowGateAdjudication(
                    decision_id=UUID(str(decision_id)),
                    verifier_outcome=verifier_outcome,
                    reference_outcome=reference_outcome,
                )
            )
        return result
