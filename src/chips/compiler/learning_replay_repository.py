"""Append-only, replayable inputs for accepted verifier-driven learning."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal
from uuid import UUID, uuid4

from chips.compiler.learning_policy import DEFAULT_LEARNING_POLICY
from chips.compiler.verification import VerificationResult


LearningReplayStatus = Literal["ready", "unavailable"]


@dataclass(frozen=True)
class LearningReplayEvent:
    """Frozen inputs required to reproduce one accepted memory-feedback decision."""

    event_id: UUID
    outcome_id: UUID
    brief_id: UUID
    tenant_id: str | None
    status: LearningReplayStatus
    reason: str | None
    decision_id: UUID | None
    decision_policy_version: str | None
    learning_policy: dict
    reward_inputs: dict


class LearningReplayRepository:
    """Persist one immutable replay-input snapshot per accepted outcome."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def capture(
        self,
        *,
        outcome_id: UUID,
        brief_id: UUID,
        tenant_id: str | None,
        verification_result: VerificationResult,
        retrieved_memories: object,
        ranked_signals: object,
        hypothesis_payload: object,
        commit: bool = True,
    ) -> LearningReplayEvent:
        """Capture immutable learning inputs or a visible unavailable condition."""
        if verification_result.outcome != "accepted":
            raise ValueError("learning replay capture requires an accepted verification result")

        existing = self._existing(outcome_id=outcome_id, tenant_id=tenant_id)
        if existing is not None:
            return existing

        decision_id: UUID | None = None
        decision_policy_version: str | None = None
        if (
            not isinstance(retrieved_memories, list)
            or not isinstance(ranked_signals, list)
            or (hypothesis_payload is not None and not isinstance(hypothesis_payload, dict))
        ):
            status: LearningReplayStatus = "unavailable"
            reason = "malformed_learning_projection"
        else:
            decisions = self._decisions_for_brief(brief_id=brief_id, tenant_id=tenant_id)
            if len(decisions) == 1:
                decision_id, decision_policy_version = decisions[0]
                status = "ready"
                reason = None
            elif not decisions:
                status = "unavailable"
                reason = "missing_decision_log"
            else:
                status = "unavailable"
                reason = "ambiguous_decision_log"

        event = LearningReplayEvent(
            event_id=uuid4(),
            outcome_id=outcome_id,
            brief_id=brief_id,
            tenant_id=tenant_id,
            status=status,
            reason=reason,
            decision_id=decision_id,
            decision_policy_version=decision_policy_version,
            learning_policy=DEFAULT_LEARNING_POLICY.snapshot(),
            reward_inputs=verification_result.to_payload(),
        )
        self._conn.execute(
            """
            INSERT INTO cortex_learning_replay_events (
                event_id, outcome_id, brief_id, tenant_id, decision_id, status,
                decision_policy_version, reason, learning_policy, reward_inputs,
                retrieved_memories, ranked_signals, hypothesis_payload
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb,
                %s::jsonb, %s::jsonb, %s::jsonb
            )
            """,
            (
                event.event_id,
                event.outcome_id,
                event.brief_id,
                event.tenant_id,
                event.decision_id,
                event.status,
                event.decision_policy_version,
                event.reason,
                json.dumps(event.learning_policy, sort_keys=True),
                json.dumps(event.reward_inputs, sort_keys=True),
                json.dumps(retrieved_memories, sort_keys=True),
                json.dumps(ranked_signals, sort_keys=True),
                json.dumps(hypothesis_payload, sort_keys=True)
                if hypothesis_payload is not None
                else None,
            ),
        )
        if commit:
            self._conn.commit()
        return event

    def backfill(self, *, tenant_id: str | None = None) -> int:
        """Rebuild missing replay events from existing lossless accepted outcomes."""
        tenant_sql = "o.tenant_id IS NULL" if tenant_id is None else "o.tenant_id = %s"
        params: tuple[object, ...] = () if tenant_id is None else (tenant_id,)
        rows = self._conn.execute(
            f"""
            SELECT o.id, o.brief_id, o.tenant_id, o.verification_payload,
                   b.retrieved_memories, b.ranked_signals, h.payload
            FROM cortex_brief_outcomes o
            JOIN cortex_briefs b ON b.brief_id = o.brief_id
            LEFT JOIN cortex_brief_hypotheses h
              ON h.brief_id = b.brief_id
             AND h.hypothesis_id = o.accepted_hypothesis_id
            LEFT JOIN cortex_learning_replay_events e ON e.outcome_id = o.id
            WHERE o.outcome = 'accepted'
              AND o.verification_payload IS NOT NULL
              AND e.event_id IS NULL
              AND {tenant_sql}
            ORDER BY o.created_at ASC, o.id ASC
            """,
            params,
        ).fetchall()
        for row in rows:
            payload = self._json_object(row[3], "verification_payload")
            verification_result = VerificationResult.from_payload(payload)
            if verification_result.outcome != "accepted":
                raise ValueError("accepted outcome verification payload is not accepted")
            self.capture(
                outcome_id=UUID(str(row[0])),
                brief_id=UUID(str(row[1])),
                tenant_id=str(row[2]) if row[2] is not None else None,
                verification_result=verification_result,
                retrieved_memories=row[4],
                ranked_signals=row[5],
                hypothesis_payload=row[6],
                commit=False,
            )
        self._conn.commit()
        return len(rows)

    def _existing(
        self, *, outcome_id: UUID, tenant_id: str | None
    ) -> LearningReplayEvent | None:
        tenant_sql = "tenant_id IS NULL" if tenant_id is None else "tenant_id = %s"
        params = (outcome_id,) if tenant_id is None else (outcome_id, tenant_id)
        row = self._conn.execute(
            f"""
            SELECT event_id, outcome_id, brief_id, tenant_id, status, reason,
                   decision_id, decision_policy_version, learning_policy, reward_inputs
            FROM cortex_learning_replay_events
            WHERE outcome_id = %s AND {tenant_sql}
            """,
            params,
        ).fetchone()
        if row is None:
            return None
        return LearningReplayEvent(
            event_id=UUID(str(row[0])),
            outcome_id=UUID(str(row[1])),
            brief_id=UUID(str(row[2])),
            tenant_id=str(row[3]) if row[3] is not None else None,
            status=row[4],
            reason=row[5],
            decision_id=UUID(str(row[6])) if row[6] is not None else None,
            decision_policy_version=row[7],
            learning_policy=self._json_object(row[8], "learning_policy"),
            reward_inputs=self._json_object(row[9], "reward_inputs"),
        )

    def _decisions_for_brief(
        self, *, brief_id: UUID, tenant_id: str | None
    ) -> list[tuple[UUID, str]]:
        tenant_sql = "tenant_id IS NULL" if tenant_id is None else "tenant_id = %s"
        params = (brief_id,) if tenant_id is None else (brief_id, tenant_id)
        rows = self._conn.execute(
            f"""
            SELECT id, policy_version
            FROM cortex_decision_log
            WHERE brief_id = %s AND {tenant_sql}
            ORDER BY created_at ASC, id ASC
            """,
            params,
        ).fetchall()
        return [(UUID(str(row[0])), str(row[1])) for row in rows]

    @staticmethod
    def _json_object(value: object, field: str) -> dict:
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            try:
                decoded = json.loads(value)
            except json.JSONDecodeError as error:
                raise ValueError(f"stored learning replay {field} is malformed") from error
            if isinstance(decoded, dict):
                return decoded
        raise ValueError(f"stored learning replay {field} is malformed")
