"""Explicit operator command for source-linked shadow-gate adjudications."""

from __future__ import annotations

import os
from uuid import UUID

import psycopg

from chips.verifier.shadow_gate_review_repository import (
    ShadowGateReview,
    ShadowGateReviewRepository,
)


def record_shadow_gate_review(
    database_url: str,
    *,
    tenant_id: str,
    decision_id: str,
    reviewer: str,
    reference_outcome: str,
    evidence_artifact_ids: list[str],
    note: str | None = None,
) -> UUID:
    """Persist one human adjudication for an existing shadow-verifier label."""
    review = ShadowGateReview(
        decision_id=UUID(decision_id),
        reviewer=reviewer,
        reference_outcome=reference_outcome,
        evidence_artifact_ids=tuple(evidence_artifact_ids),
        note=note,
    )
    connection = psycopg.connect(database_url)
    try:
        return ShadowGateReviewRepository(connection).record(review, tenant_id=tenant_id)
    finally:
        connection.close()


def main() -> None:
    review_id = record_shadow_gate_review(
        os.environ["CHIPS_DB_URL"],
        tenant_id=os.environ["CHIPS_SHADOW_GATE_TENANT_ID"],
        decision_id=os.environ["CHIPS_SHADOW_GATE_DECISION_ID"],
        reviewer=os.environ["CHIPS_SHADOW_GATE_REVIEWER"],
        reference_outcome=os.environ["CHIPS_SHADOW_GATE_REFERENCE_OUTCOME"],
        evidence_artifact_ids=os.environ["CHIPS_SHADOW_GATE_EVIDENCE_IDS"].split(","),
        note=os.getenv("CHIPS_SHADOW_GATE_NOTE"),
    )
    print(review_id)
