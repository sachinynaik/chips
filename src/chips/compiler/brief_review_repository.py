from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

import psycopg

from chips.compiler.models import BriefReview


@dataclass(frozen=True)
class RecordedBriefReview:
    review_id: UUID
    brief_id: UUID
    tenant_id: str | None
    reviewer: str
    verdict: str
    created_at: datetime | None
    deduplicated: bool = False


class BriefReviewRepository:
    """Append-only storage for advisory brief reviews.

    This repository intentionally has no learning, constraint, or verifier
    dependency. Review interpretation remains a later, explicitly governed
    decision rather than an implicit feedback side effect.
    """

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def record(
        self,
        review: BriefReview,
        *,
        tenant_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> RecordedBriefReview:
        brief_row = self._conn.execute(
            "SELECT tenant_id FROM cortex_briefs WHERE brief_id = %s",
            (str(review.brief_id),),
        ).fetchone()
        if brief_row is None:
            raise ValueError(f"brief_id not found: {review.brief_id}")
        stored_tenant = str(brief_row[0]) if brief_row[0] else None
        if stored_tenant is not None and tenant_id is not None and stored_tenant != tenant_id:
            raise ValueError(
                f"tenant_id mismatch: brief belongs to tenant {stored_tenant!r}, "
                f"got {tenant_id!r}"
            )

        if idempotency_key is not None:
            existing = self._conn.execute(
                """
                SELECT id, created_at
                FROM cortex_brief_reviews
                WHERE brief_id = %s AND idempotency_key = %s
                """,
                (str(review.brief_id), idempotency_key),
            ).fetchone()
            if existing is not None:
                return RecordedBriefReview(
                    review_id=UUID(str(existing[0])),
                    brief_id=review.brief_id,
                    tenant_id=stored_tenant,
                    reviewer=review.reviewer,
                    verdict=review.verdict,
                    created_at=existing[1],
                    deduplicated=True,
                )

        review_id = uuid4()
        row = self._conn.execute(
            """
            INSERT INTO cortex_brief_reviews (
                id, brief_id, tenant_id, reviewer, verdict,
                relevance, completeness, clarity, constraint_safety,
                cited_evidence_ids, findings, note, idempotency_key
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s::jsonb, %s::jsonb, %s, %s
            )
            RETURNING created_at
            """,
            (
                str(review_id),
                str(review.brief_id),
                # F3: a review belongs to its brief's tenant, never to whatever the caller passed.
                stored_tenant,
                review.reviewer,
                review.verdict,
                review.relevance,
                review.completeness,
                review.clarity,
                review.constraint_safety,
                json.dumps(list(review.cited_evidence_ids)),
                json.dumps(list(review.findings)),
                review.note,
                idempotency_key,
            ),
        ).fetchone()
        self._conn.commit()
        assert row is not None
        return RecordedBriefReview(
            review_id=review_id,
            brief_id=review.brief_id,
            tenant_id=stored_tenant,
            reviewer=review.reviewer,
            verdict=review.verdict,
            created_at=row[0],
        )
