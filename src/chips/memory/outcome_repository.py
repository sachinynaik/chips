from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Callable, Literal, cast
from uuid import UUID

import psycopg
from psycopg import sql

from chips.compiler.brief_hypothesis_repository import BriefHypothesisRepository
from chips.compiler.constraint_candidate_repository import ConstraintCandidateRepository
from chips.compiler.constraint_retire_suggestion_repository import (
    ConstraintRetireSuggestionRepository,
)
from chips.compiler.learning_replay_repository import LearningReplayRepository
from chips.compiler.models import ConstraintCandidate
from chips.compiler.verification import VerificationResult, validate_source_artifacts
from chips.verifier.lifecycle_repository import VerificationLifecycleRepository

OutcomeValue = Literal[
    "accepted",
    "rejected",
    "ignored",
    "inconclusive",
    "verification_unavailable",
]


@dataclass(frozen=True)
class RecordedOutcome:
    outcome_id: UUID
    brief_id: UUID
    tenant_id: str | None
    outcome: OutcomeValue
    note: str | None
    created_at: datetime | None
    accepted_hypothesis_id: str | None = None
    rejected_hypothesis_id: str | None = None
    candidate_id: UUID | None = None
    resolved_constraint_ids: tuple[UUID, ...] = ()
    retire_suggestion_ids: tuple[UUID, ...] = ()
    deduplicated: bool = False


class BriefOutcomeRepository:
    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    @staticmethod
    def _encode_resolved_constraint_ids(
        resolved_constraint_ids: list[UUID] | None,
    ) -> str:
        return json.dumps([str(value) for value in (resolved_constraint_ids or [])])

    @staticmethod
    def _merge_edited_files(
        existing_files: list[str] | None,
        edited_files: list[str] | None,
    ) -> list[str]:
        merged: list[str] = []
        for file_path in existing_files or []:
            if file_path and file_path not in merged:
                merged.append(file_path)
        for file_path in edited_files or []:
            if file_path and file_path not in merged:
                merged.append(file_path)
        return merged

    @staticmethod
    def _decode_outcome_authority(
        row: tuple | list,
    ) -> tuple[str | None, tuple[UUID, ...]]:
        accepted = str(row[5]) if len(row) > 5 and row[5] else None
        resolved = tuple(UUID(str(value)) for value in (row[6] or [])) if len(row) > 6 else ()
        return accepted, resolved

    @staticmethod
    def _assert_idempotent_outcome_matches(
        *,
        stored_outcome: object,
        stored_note: object,
        stored_accepted_hypothesis_id: object,
        stored_resolved_constraint_ids: object,
        stored_rejected_hypothesis_id: object,
        submitted_outcome: OutcomeValue,
        submitted_note: str | None,
        submitted_accepted_hypothesis_id: str | None,
        submitted_resolved_constraint_ids: list[UUID] | None,
        submitted_rejected_hypothesis_id: str | None,
    ) -> None:
        """Fail closed when an idempotency key is reused for another outcome."""

        stored_values = (
            stored_resolved_constraint_ids
            if isinstance(stored_resolved_constraint_ids, (list, tuple))
            else ()
        )
        stored_constraints = tuple(sorted(str(value) for value in stored_values))
        submitted_constraints = tuple(
            sorted(str(value) for value in (submitted_resolved_constraint_ids or []))
        )
        matches = (
            BriefOutcomeRepository._decode_outcome_value(stored_outcome)
            == submitted_outcome
            and stored_note == submitted_note
            and (
                str(stored_accepted_hypothesis_id)
                if stored_accepted_hypothesis_id
                else None
            )
            == submitted_accepted_hypothesis_id
            and stored_constraints == submitted_constraints
            and (
                str(stored_rejected_hypothesis_id)
                if stored_rejected_hypothesis_id
                else None
            )
            == submitted_rejected_hypothesis_id
        )
        if not matches:
            raise ValueError("idempotent outcome conflicts with the stored request")

    @staticmethod
    def _should_enqueue_retire_suggestions(
        outcome: OutcomeValue,
        resolved_constraint_ids: list[UUID] | tuple[UUID, ...] | None,
    ) -> bool:
        return outcome == "accepted" and bool(resolved_constraint_ids)

    @staticmethod
    def _assert_resolved_constraints_have_authority(
        *,
        outcome: OutcomeValue,
        accepted_hypothesis_id: str | None,
        resolved_constraint_ids: list[UUID] | tuple[UUID, ...] | None,
    ) -> None:
        if (
            outcome == "accepted"
            and resolved_constraint_ids
            and accepted_hypothesis_id is None
        ):
            raise ValueError(
                "accepted_hypothesis_id is required when accepted outcomes resolve constraints"
            )

    def _assert_known_accepted_hypothesis(
        self,
        *,
        brief_id: UUID,
        tenant_id: str | None,
        accepted_hypothesis_id: str | None,
    ) -> None:
        if accepted_hypothesis_id is None:
            return
        if not BriefHypothesisRepository(self._conn).exists(
            brief_id=brief_id,
            hypothesis_id=accepted_hypothesis_id,
            tenant_id=tenant_id,
        ):
            raise ValueError(
                f"accepted hypothesis not found for brief {brief_id}: {accepted_hypothesis_id}"
            )

    @staticmethod
    def _assert_verification_outcome_matches(
        *,
        outcome: OutcomeValue,
        verification_result: VerificationResult | None,
    ) -> None:
        if verification_result is not None and outcome != verification_result.outcome:
            raise ValueError(
                "outcome conflicts with deterministic verification result: "
                f"expected {verification_result.outcome!r}, got {outcome!r}"
            )

    @staticmethod
    def _assert_rejected_hypothesis_authority(
        *,
        verification_result: VerificationResult | None,
        rejected_hypothesis_id: str | None,
    ) -> None:
        is_verified_rejection = (
            verification_result is not None
            and verification_result.outcome == "rejected"
        )
        if is_verified_rejection and not rejected_hypothesis_id:
            raise ValueError(
                "rejected_hypothesis_id is required for a deterministic rejected outcome"
            )
        if not is_verified_rejection and rejected_hypothesis_id is not None:
            raise ValueError(
                "rejected_hypothesis_id is only valid for a deterministic rejected outcome"
            )

    @staticmethod
    def _decode_outcome_value(value: object) -> OutcomeValue:
        normalized = str(value)
        allowed: set[str] = {
            "accepted",
            "rejected",
            "ignored",
            "inconclusive",
            "verification_unavailable",
        }
        if normalized not in allowed:
            raise ValueError(f"unknown persisted outcome: {normalized!r}")
        return cast(OutcomeValue, normalized)

    def _reconcile_existing_verification_lifecycle(
        self,
        *,
        brief_id: UUID,
        tenant_id: str | None,
        outcome_id: UUID,
        stored_payload: object,
        submitted_result: VerificationResult | None,
    ) -> bool:
        """Backfill only a missing lifecycle from the stored lossless payload.

        Idempotency must never let a retry replace or invent verification
        evidence. A legacy verified outcome with no durable payload therefore
        fails closed instead of accepting the retry's transient payload.
        """

        if submitted_result is None:
            return False
        if not isinstance(stored_payload, dict):
            raise ValueError("idempotent verified outcome lacks a lossless payload")
        stored_result = VerificationResult.from_payload(stored_payload)
        if stored_result != submitted_result:
            raise ValueError("idempotent verification result conflicts with stored evidence")

        lifecycle = VerificationLifecycleRepository(self._conn)
        existing = lifecycle.get_for_brief(brief_id=brief_id, tenant_id=tenant_id)
        matching = [replay for replay in existing if replay.outcome_id == outcome_id]
        if matching:
            if len(matching) != 1 or matching[0].verification_result != stored_result:
                raise ValueError("stored verification lifecycle conflicts with outcome evidence")
            return False

        verification_id = lifecycle.begin(
            brief_id=brief_id,
            tenant_id=tenant_id,
            commit=False,
        )
        lifecycle.mark_verifying(
            verification_id=verification_id,
            tenant_id=tenant_id,
            commit=False,
        )
        lifecycle.complete(
            verification_id=verification_id,
            tenant_id=tenant_id,
            verification_result=stored_result,
            outcome_id=outcome_id,
            commit=False,
        )
        return True

    @staticmethod
    def _candidate_from_verified_rejection(
        *,
        brief_id: UUID,
        tenant_id: str | None,
        scope: str | None,
        hypothesis_id: str,
        payload: dict,
    ) -> ConstraintCandidate:
        """Build a human-review candidate only from durable hypothesis data."""
        claim = payload.get("claim")
        mechanism = payload.get("mechanism")
        cited_evidence = payload.get("cited_evidence")
        if not isinstance(claim, str) or not claim:
            raise ValueError("stored hypothesis payload has no valid claim")
        if not isinstance(mechanism, str) or not mechanism:
            raise ValueError("stored hypothesis payload has no valid mechanism")
        if not isinstance(cited_evidence, list) or any(
            not isinstance(evidence_id, str) or not evidence_id
            for evidence_id in cited_evidence
        ):
            raise ValueError("stored hypothesis payload has invalid cited_evidence")

        target: dict[str, str] = {}
        for key, target_key in (("touched_paths", "path"), ("touched_symbols", "symbol")):
            values = payload.get(key, [])
            if not isinstance(values, list) or any(
                not isinstance(value, str) or not value for value in values
            ):
                raise ValueError(f"stored hypothesis payload has invalid {key}")
            unique_values = sorted(set(values))
            if len(unique_values) == 1:
                target[target_key] = unique_values[0]

        return ConstraintCandidate(
            claim=claim,
            mechanism=mechanism,
            cited_evidence=cited_evidence,
            source_brief_id=brief_id,
            source_hypothesis_id=hypothesis_id,
            tenant_id=tenant_id,
            # A rejected hypothesis must retain its source brief's scope. Falling
            # back to '*' here would turn a local regression into a tenant-wide rule.
            scope=scope,
            proposed_target=target,
        )

    def record(
        self,
        brief_id: UUID,
        outcome: OutcomeValue,
        note: str | None = None,
        tenant_id: str | None = None,
        idempotency_key: str | None = None,
        edited_files: list[str] | None = None,
        accepted_hypothesis_id: str | None = None,
        resolved_constraint_ids: list[UUID] | None = None,
        verification_result: VerificationResult | None = None,
        rejected_hypothesis_id: str | None = None,
        source_artifact_resolver: Callable[[str], object | None] | None = None,
        commit: bool = True,
    ) -> UUID:
        """Append an outcome for a brief. Append-only — never overwrites.

        If idempotency_key is provided and a row with the same (brief_id,
        idempotency_key) already exists, the existing outcome ID is returned
        without error (idempotent retry).

        Raises:
            ValueError: brief_id not found in cortex_briefs.
            ValueError: tenant_id does not match the brief's stored tenant_id.
        """
        self._validate_verification_sources(
            verification_result, source_artifact_resolver
        )

        # Brief existence + tenant validation
        brief_row = self._conn.execute(
            # V7: lock the row; agent_edited_files is read, merged and written back.
            "SELECT tenant_id, agent_edited_files, scope FROM cortex_briefs WHERE brief_id = %s FOR UPDATE",
            (str(brief_id),),
        ).fetchone()
        if brief_row is None:
            raise ValueError(f"brief_id not found: {brief_id}")
        stored_tenant = str(brief_row[0]) if brief_row[0] else None
        stored_files = list(brief_row[1] or [])
        if stored_tenant is not None and tenant_id is not None and stored_tenant != tenant_id:
            raise ValueError(
                f"tenant_id mismatch: brief belongs to tenant {stored_tenant!r}, "
                f"got {tenant_id!r}"
            )
        effective_tenant_id = tenant_id if tenant_id is not None else stored_tenant

        self._assert_verification_outcome_matches(
            outcome=outcome,
            verification_result=verification_result,
        )
        self._assert_rejected_hypothesis_authority(
            verification_result=verification_result,
            rejected_hypothesis_id=rejected_hypothesis_id,
        )
        if rejected_hypothesis_id is not None:
            raise ValueError(
                "verified rejected outcomes must be recorded with record_with_ack"
            )

        merged_files = (
            self._merge_edited_files(stored_files, edited_files)
            if edited_files
            else None
        )

        # Idempotency: return existing ID if already recorded with this key
        if idempotency_key is not None:
            existing = self._conn.execute(
                """
                SELECT
                    id, tenant_id, outcome, note, accepted_hypothesis_id,
                    resolved_constraint_ids, verification_payload, rejected_hypothesis_id
                FROM cortex_brief_outcomes
                WHERE brief_id = %s AND idempotency_key = %s
                """,
                (str(brief_id), idempotency_key),
            ).fetchone()
            if existing is not None:
                existing_id = UUID(str(existing[0]))
                stored_payload = existing[6]
                stored_accepted_hypothesis_id = existing[4]
                self._assert_idempotent_outcome_matches(
                    stored_outcome=existing[2],
                    stored_note=existing[3],
                    stored_accepted_hypothesis_id=stored_accepted_hypothesis_id,
                    stored_resolved_constraint_ids=existing[5],
                    stored_rejected_hypothesis_id=existing[7],
                    submitted_outcome=outcome,
                    submitted_note=note,
                    submitted_accepted_hypothesis_id=accepted_hypothesis_id,
                    submitted_resolved_constraint_ids=resolved_constraint_ids,
                    submitted_rejected_hypothesis_id=rejected_hypothesis_id,
                )
                lifecycle_reconciled = self._reconcile_existing_verification_lifecycle(
                    brief_id=brief_id,
                    tenant_id=effective_tenant_id,
                    outcome_id=existing_id,
                    stored_payload=stored_payload,
                    submitted_result=verification_result,
                )
                replay_reconciled = False
                if isinstance(stored_payload, dict):
                    stored_verification = VerificationResult.from_payload(stored_payload)
                    if stored_verification.outcome == "accepted":
                        self._capture_learning_replay(
                            outcome_id=existing_id,
                            brief_id=brief_id,
                            tenant_id=effective_tenant_id,
                            verification_result=stored_verification,
                            accepted_hypothesis_id=(
                                str(stored_accepted_hypothesis_id)
                                if stored_accepted_hypothesis_id
                                else None
                            ),
                        )
                        replay_reconciled = True
                files_reconciled = merged_files is not None and merged_files != stored_files
                if files_reconciled:
                    self._conn.execute(
                        "UPDATE cortex_briefs SET agent_edited_files = %s WHERE brief_id = %s",
                        (merged_files, str(brief_id)),
                    )
                if commit and (files_reconciled or lifecycle_reconciled or replay_reconciled):
                    self._conn.commit()
                return existing_id

        self._assert_resolved_constraints_have_authority(
            outcome=outcome,
            accepted_hypothesis_id=accepted_hypothesis_id,
            resolved_constraint_ids=resolved_constraint_ids,
        )
        self._assert_known_accepted_hypothesis(
            brief_id=brief_id,
            tenant_id=effective_tenant_id,
            accepted_hypothesis_id=accepted_hypothesis_id,
        )

        lifecycle = None
        verification_id = None
        if verification_result is not None:
            lifecycle = VerificationLifecycleRepository(self._conn)
            verification_id = lifecycle.begin(
                brief_id=brief_id,
                tenant_id=effective_tenant_id,
                commit=False,
            )
            lifecycle.mark_verifying(
                verification_id=verification_id,
                tenant_id=effective_tenant_id,
                commit=False,
            )

        if merged_files is not None and merged_files != stored_files:
            self._conn.execute(
                "UPDATE cortex_briefs SET agent_edited_files = %s WHERE brief_id = %s",
                (merged_files, str(brief_id)),
            )

        row = self._conn.execute(
            """
            INSERT INTO cortex_brief_outcomes (
                brief_id, tenant_id, outcome, note,
                accepted_hypothesis_id, resolved_constraint_ids, verification_payload,
                idempotency_key
            )
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)
            RETURNING id
            """,
            (
                str(brief_id),
                effective_tenant_id,
                outcome,
                note,
                accepted_hypothesis_id,
                self._encode_resolved_constraint_ids(resolved_constraint_ids),
                json.dumps(verification_result.to_payload()) if verification_result else None,
                idempotency_key,
            ),
        ).fetchone()
        assert row is not None
        if lifecycle is not None:
            assert verification_id is not None
            assert verification_result is not None
            lifecycle.complete(
                verification_id=verification_id,
                tenant_id=effective_tenant_id,
                verification_result=verification_result,
                outcome_id=UUID(str(row[0])),
                commit=False,
            )
        if verification_result is not None:
            self._capture_learning_replay(
                outcome_id=UUID(str(row[0])),
                brief_id=brief_id,
                tenant_id=effective_tenant_id,
                verification_result=verification_result,
                accepted_hypothesis_id=accepted_hypothesis_id,
            )
        if commit:
            self._conn.commit()
        return UUID(str(row[0]))

    def record_with_ack(
        self,
        brief_id: UUID,
        outcome: OutcomeValue,
        note: str | None = None,
        tenant_id: str | None = None,
        idempotency_key: str | None = None,
        edited_files: list[str] | None = None,
        accepted_hypothesis_id: str | None = None,
        resolved_constraint_ids: list[UUID] | None = None,
        verification_result: VerificationResult | None = None,
        rejected_hypothesis_id: str | None = None,
        source_artifact_resolver: Callable[[str], object | None] | None = None,
        commit: bool = True,
    ) -> RecordedOutcome:
        self._validate_verification_sources(
            verification_result, source_artifact_resolver
        )
        brief_row = self._conn.execute(
            # V7: lock the row; agent_edited_files is read, merged and written back.
            "SELECT tenant_id, agent_edited_files, scope FROM cortex_briefs WHERE brief_id = %s FOR UPDATE",
            (str(brief_id),),
        ).fetchone()
        if brief_row is None:
            raise ValueError(f"brief_id not found: {brief_id}")
        stored_tenant = str(brief_row[0]) if brief_row[0] else None
        stored_files = list(brief_row[1] or [])
        if stored_tenant is not None and tenant_id is not None and stored_tenant != tenant_id:
            raise ValueError(
                f"tenant_id mismatch: brief belongs to tenant {stored_tenant!r}, "
                f"got {tenant_id!r}"
            )
        effective_tenant_id = tenant_id if tenant_id is not None else stored_tenant

        self._assert_verification_outcome_matches(
            outcome=outcome,
            verification_result=verification_result,
        )
        self._assert_rejected_hypothesis_authority(
            verification_result=verification_result,
            rejected_hypothesis_id=rejected_hypothesis_id,
        )

        merged_files = (
            self._merge_edited_files(stored_files, edited_files)
            if edited_files
            else None
        )

        if idempotency_key is not None:
            existing = self._conn.execute(
                """
                SELECT
                    id, tenant_id, outcome, note, created_at,
                    accepted_hypothesis_id, resolved_constraint_ids,
                    verification_payload, rejected_hypothesis_id,
                    (
                        SELECT candidate.id
                        FROM cortex_constraint_candidates candidate
                        WHERE candidate.source_brief_outcome_id = outcome.id
                        ORDER BY candidate.created_at ASC, candidate.id ASC
                        LIMIT 1
                    ) AS candidate_id
                FROM cortex_brief_outcomes outcome
                WHERE outcome.brief_id = %s AND outcome.idempotency_key = %s
                """,
                (str(brief_id), idempotency_key),
            ).fetchone()
            if existing is not None:
                self._assert_idempotent_outcome_matches(
                    stored_outcome=existing[2],
                    stored_note=existing[3],
                    stored_accepted_hypothesis_id=existing[5],
                    stored_resolved_constraint_ids=existing[6],
                    stored_rejected_hypothesis_id=(
                        existing[8] if len(existing) > 8 else None
                    ),
                    submitted_outcome=outcome,
                    submitted_note=note,
                    submitted_accepted_hypothesis_id=accepted_hypothesis_id,
                    submitted_resolved_constraint_ids=resolved_constraint_ids,
                    submitted_rejected_hypothesis_id=rejected_hypothesis_id,
                )
                lifecycle_reconciled = self._reconcile_existing_verification_lifecycle(
                    brief_id=brief_id,
                    tenant_id=effective_tenant_id,
                    outcome_id=UUID(str(existing[0])),
                    stored_payload=existing[7],
                    submitted_result=verification_result,
                )
                accepted, resolved = self._decode_outcome_authority(existing)
                existing_outcome = self._decode_outcome_value(existing[2])
                replay_reconciled = False
                if isinstance(existing[7], dict):
                    stored_verification = VerificationResult.from_payload(existing[7])
                    if stored_verification.outcome == "accepted":
                        self._capture_learning_replay(
                            outcome_id=UUID(str(existing[0])),
                            brief_id=brief_id,
                            tenant_id=effective_tenant_id,
                            verification_result=stored_verification,
                            accepted_hypothesis_id=accepted,
                        )
                        replay_reconciled = True
                retire_suggestion_ids = (
                    tuple(
                        ConstraintRetireSuggestionRepository(self._conn).enqueue_many(
                            source_brief_outcome_id=UUID(str(existing[0])),
                            source_brief_id=brief_id,
                            constraint_ids=list(resolved),
                            tenant_id=effective_tenant_id,
                            accepted_hypothesis_id=accepted,
                        )
                    )
                    if self._should_enqueue_retire_suggestions(existing_outcome, resolved)
                    else ()
                )
                files_reconciled = merged_files is not None and merged_files != stored_files
                if files_reconciled:
                    self._conn.execute(
                        "UPDATE cortex_briefs SET agent_edited_files = %s WHERE brief_id = %s",
                        (merged_files, str(brief_id)),
                    )
                if commit and (
                    files_reconciled
                    or retire_suggestion_ids
                    or lifecycle_reconciled
                    or replay_reconciled
                ):
                    self._conn.commit()
                return RecordedOutcome(
                    outcome_id=UUID(str(existing[0])),
                    brief_id=brief_id,
                    tenant_id=str(existing[1]) if existing[1] else None,
                    outcome=existing_outcome,
                    note=existing[3],
                    created_at=existing[4],
                    accepted_hypothesis_id=accepted,
                    rejected_hypothesis_id=(
                        str(existing[8]) if len(existing) > 8 and existing[8] else None
                    ),
                    candidate_id=(
                        UUID(str(existing[9]))
                        if len(existing) > 9 and existing[9]
                        else None
                    ),
                    resolved_constraint_ids=resolved,
                    retire_suggestion_ids=retire_suggestion_ids,
                    deduplicated=True,
                )

        self._assert_resolved_constraints_have_authority(
            outcome=outcome,
            accepted_hypothesis_id=accepted_hypothesis_id,
            resolved_constraint_ids=resolved_constraint_ids,
        )
        self._assert_known_accepted_hypothesis(
            brief_id=brief_id,
            tenant_id=effective_tenant_id,
            accepted_hypothesis_id=accepted_hypothesis_id,
        )
        candidate = None
        if rejected_hypothesis_id is not None:
            if len(brief_row) < 3:
                raise ValueError(
                    "brief scope is unavailable; cannot create a constraint candidate"
                )
            stored_scope = str(brief_row[2]) if brief_row[2] else None
            payload = BriefHypothesisRepository(self._conn).get(
                brief_id=brief_id,
                hypothesis_id=rejected_hypothesis_id,
                tenant_id=effective_tenant_id,
            )
            if payload is None:
                raise ValueError(
                    f"rejected_hypothesis_id not found for brief: {rejected_hypothesis_id!r}"
                )
            candidate = self._candidate_from_verified_rejection(
                brief_id=brief_id,
                tenant_id=effective_tenant_id,
                scope=stored_scope,
                hypothesis_id=rejected_hypothesis_id,
                payload=payload,
            )

        lifecycle = None
        verification_id = None
        if verification_result is not None:
            lifecycle = VerificationLifecycleRepository(self._conn)
            verification_id = lifecycle.begin(
                brief_id=brief_id,
                tenant_id=effective_tenant_id,
                commit=False,
            )
            lifecycle.mark_verifying(
                verification_id=verification_id,
                tenant_id=effective_tenant_id,
                commit=False,
            )

        if merged_files is not None and merged_files != stored_files:
            self._conn.execute(
                "UPDATE cortex_briefs SET agent_edited_files = %s WHERE brief_id = %s",
                (merged_files, str(brief_id)),
            )

        row = self._conn.execute(
            """
            INSERT INTO cortex_brief_outcomes (
                brief_id, tenant_id, outcome, note,
                accepted_hypothesis_id, resolved_constraint_ids, verification_payload,
                rejected_hypothesis_id, idempotency_key
            )
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s)
            RETURNING
                id, tenant_id, outcome, note, created_at,
                accepted_hypothesis_id, resolved_constraint_ids
            """,
            (
                str(brief_id),
                effective_tenant_id,
                outcome,
                note,
                accepted_hypothesis_id,
                self._encode_resolved_constraint_ids(resolved_constraint_ids),
                json.dumps(verification_result.to_payload()) if verification_result else None,
                rejected_hypothesis_id,
                idempotency_key,
            ),
        ).fetchone()
        assert row is not None
        recorded_outcome = self._decode_outcome_value(row[2])
        candidate_id = (
            ConstraintCandidateRepository(self._conn).enqueue(
                replace(
                    candidate,
                    source_brief_outcome_id=UUID(str(row[0])),
                ),
                commit=False,
            )
            if candidate is not None
            else None
        )
        retire_suggestion_ids = tuple(
            ConstraintRetireSuggestionRepository(self._conn).enqueue_many(
                source_brief_outcome_id=UUID(str(row[0])),
                source_brief_id=brief_id,
                constraint_ids=resolved_constraint_ids or [],
                tenant_id=effective_tenant_id,
            accepted_hypothesis_id=accepted_hypothesis_id,
        )
        ) if self._should_enqueue_retire_suggestions(recorded_outcome, resolved_constraint_ids) else ()
        if lifecycle is not None:
            assert verification_id is not None
            assert verification_result is not None
            lifecycle.complete(
                verification_id=verification_id,
                tenant_id=effective_tenant_id,
                verification_result=verification_result,
                outcome_id=UUID(str(row[0])),
                commit=False,
            )
        if verification_result is not None:
            self._capture_learning_replay(
                outcome_id=UUID(str(row[0])),
                brief_id=brief_id,
                tenant_id=effective_tenant_id,
                verification_result=verification_result,
                accepted_hypothesis_id=str(row[5]) if row[5] else None,
            )
        if commit:
            self._conn.commit()
        return RecordedOutcome(
            outcome_id=UUID(str(row[0])),
            brief_id=brief_id,
            tenant_id=str(row[1]) if row[1] else None,
            outcome=recorded_outcome,
            note=row[3],
            created_at=row[4],
            accepted_hypothesis_id=str(row[5]) if row[5] else None,
            rejected_hypothesis_id=rejected_hypothesis_id,
            candidate_id=candidate_id,
            resolved_constraint_ids=tuple(
                UUID(str(value)) for value in (row[6] or [])
            ),
            retire_suggestion_ids=retire_suggestion_ids,
            deduplicated=False,
        )

    def _capture_learning_replay(
        self,
        *,
        outcome_id: UUID,
        brief_id: UUID,
        tenant_id: str | None,
        verification_result: VerificationResult,
        accepted_hypothesis_id: str | None,
    ) -> None:
        """Snapshot accepted verifier inputs inside the outcome transaction."""
        if verification_result.outcome != "accepted":
            return
        source = self._conn.execute(
            """
            SELECT b.retrieved_memories, b.ranked_signals, h.payload
            FROM cortex_briefs b
            LEFT JOIN cortex_brief_hypotheses h
              ON h.brief_id = b.brief_id
             AND h.hypothesis_id = %s
            WHERE b.brief_id = %s
            """,
            (accepted_hypothesis_id, brief_id),
        ).fetchone()
        if source is None:
            raise ValueError("accepted outcome learning source brief is missing")
        retrieved_memories = source[0]
        ranked_signals = source[1]
        hypothesis_payload = source[2]
        if not isinstance(retrieved_memories, list) or not isinstance(ranked_signals, list):
            raise ValueError("accepted outcome learning source projection is malformed")
        if hypothesis_payload is not None and not isinstance(hypothesis_payload, dict):
            raise ValueError("accepted outcome hypothesis payload is malformed")
        LearningReplayRepository(self._conn).capture(
            outcome_id=outcome_id,
            brief_id=brief_id,
            tenant_id=tenant_id,
            verification_result=verification_result,
            retrieved_memories=retrieved_memories,
            ranked_signals=ranked_signals,
            hypothesis_payload=hypothesis_payload,
            commit=False,
        )

    @staticmethod
    def _validate_verification_sources(
        verification_result: VerificationResult | None,
        source_artifact_resolver: Callable[[str], object | None] | None,
    ) -> None:
        if verification_result is None:
            return
        if source_artifact_resolver is None:
            raise ValueError("lossless artifact resolver is required for verifier outcomes")
        validate_source_artifacts(verification_result, source_artifact_resolver)

    def get_for_brief(
        self, brief_id: UUID, tenant_id: str | None = None
    ) -> list[dict]:
        """Return all outcomes for a brief ordered by created_at asc."""
        from chips.tenant import build_tenant_scope

        scoped = build_tenant_scope(["brief_id = %s"], [str(brief_id)], tenant_id)
        conditions = [sql.SQL("brief_id = %s")]
        if tenant_id is not None:
            conditions.append(sql.SQL("tenant_id = %s"))
        query = sql.SQL(
            """
            SELECT
                id, brief_id, tenant_id, outcome, note, created_at,
                accepted_hypothesis_id, resolved_constraint_ids, verification_payload,
                rejected_hypothesis_id
            FROM cortex_brief_outcomes
            WHERE {}
            ORDER BY created_at ASC, id ASC
            """
        ).format(sql.SQL(" AND ").join(conditions))
        rows = self._conn.execute(
            query,
            tuple(scoped.params),
        ).fetchall()
        return [
            {
                "id": str(row[0]),
                "brief_id": str(row[1]),
                "tenant_id": str(row[2]) if row[2] else None,
                "outcome": row[3],
                "note": row[4],
                "created_at": row[5].isoformat() if row[5] else None,
                "accepted_hypothesis_id": str(row[6]) if row[6] else None,
                "resolved_constraint_ids": [str(value) for value in (row[7] or [])],
                "verification_payload": row[8],
                "rejected_hypothesis_id": str(row[9]) if row[9] else None,
            }
            for row in rows
        ]
