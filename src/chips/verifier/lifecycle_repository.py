"""Append-only persistence for deterministic verification lifecycle events."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal
from uuid import UUID, uuid4

from chips.compiler.verification import VerificationResult


VerificationLifecycleState = Literal[
    "submitted",
    "verifying",
    "accepted",
    "rejected",
    "inconclusive",
    "verification_unavailable",
]

_TERMINAL_STATES = frozenset(
    {"accepted", "rejected", "inconclusive", "verification_unavailable"}
)


@dataclass(frozen=True)
class VerificationLifecycleEvent:
    event_id: UUID
    verification_id: UUID
    brief_id: UUID
    tenant_id: str | None
    event_index: int
    state: VerificationLifecycleState


@dataclass(frozen=True)
class VerificationLifecycleReplay:
    verification_id: UUID
    brief_id: UUID
    tenant_id: str | None
    events: tuple[VerificationLifecycleEvent, ...]
    verification_result: VerificationResult | None
    outcome_id: UUID | None


def _validate_replay_chain(events: tuple[VerificationLifecycleEvent, ...]) -> None:
    """Reject corrupt persisted lifecycle rows before interpreting their outcome."""

    states = tuple(event.state for event in events)
    indices = tuple(event.event_index for event in events)
    if not events or indices != tuple(range(1, len(events) + 1)):
        raise ValueError("verification lifecycle event indices must be contiguous from one")
    if states[0] != "submitted":
        raise ValueError("verification lifecycle must begin with submitted")

    terminal_indices = [
        index for index, state in enumerate(states) if state in _TERMINAL_STATES
    ]
    if len(terminal_indices) != 1:
        raise ValueError("verification lifecycle must contain exactly one terminal state")
    if len(states) < 3 or states[1] != "verifying":
        raise ValueError("verification lifecycle must be verifying before terminal state")
    if terminal_indices[0] != len(states) - 1:
        raise ValueError("verification lifecycle terminal state must be last")


class VerificationLifecycleRepository:
    """Append lifecycle events without mutating prior verification evidence."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def begin(
        self,
        *,
        brief_id: UUID,
        tenant_id: str | None,
        verification_id: UUID | None = None,
        commit: bool = True,
    ) -> UUID:
        """Create the only permitted first event for one verification."""

        self._stored_tenant(brief_id, tenant_id)
        value = verification_id or uuid4()
        self._append(
            verification_id=value,
            brief_id=brief_id,
            tenant_id=tenant_id,
            event_index=1,
            state="submitted",
            source_artifact_ids=(),
            verification_payload=None,
            outcome_id=None,
        )
        if commit:
            self._conn.commit()
        return value

    def mark_verifying(
        self,
        *,
        verification_id: UUID,
        tenant_id: str | None,
        commit: bool = True,
    ) -> VerificationLifecycleEvent:
        """Append the in-progress event after a submitted verification."""

        event = self._next_event(
            verification_id=verification_id,
            tenant_id=tenant_id,
            expected_states=("submitted",),
            state="verifying",
            source_artifact_ids=(),
            verification_payload=None,
            outcome_id=None,
        )
        if commit:
            self._conn.commit()
        return event

    def complete(
        self,
        *,
        verification_id: UUID,
        tenant_id: str | None,
        verification_result: VerificationResult,
        outcome_id: UUID,
        commit: bool = True,
    ) -> VerificationLifecycleEvent:
        """Append a terminal event derived solely from deterministic checks."""

        source_artifact_ids = tuple(
            sorted(
                {
                    artifact_id
                    for check in verification_result.checks
                    for artifact_id in check.source_artifact_ids
                }
            )
        )
        event = self._next_event(
            verification_id=verification_id,
            tenant_id=tenant_id,
            expected_states=("submitted", "verifying"),
            state=verification_result.outcome,
            source_artifact_ids=source_artifact_ids,
            verification_payload=verification_result.to_payload(),
            outcome_id=outcome_id,
        )
        if commit:
            self._conn.commit()
        return event

    def get_for_brief(
        self, *, brief_id: UUID, tenant_id: str | None
    ) -> tuple[VerificationLifecycleReplay, ...]:
        """Reconstruct terminal verification evidence without trusting projections."""

        tenant_sql = "tenant_id IS NULL" if tenant_id is None else "tenant_id = %s"
        params = (brief_id,) if tenant_id is None else (brief_id, tenant_id)
        rows = self._conn.execute(
            f"""
            SELECT
                event_id, verification_id, brief_id, tenant_id, event_index, state,
                verification_payload, outcome_id
            FROM cortex_verification_lifecycle_events
            WHERE brief_id = %s AND {tenant_sql}
            ORDER BY verification_id ASC, event_index ASC
            """,
            params,
        ).fetchall()
        grouped: dict[UUID, list[tuple]] = {}
        for row in rows:
            grouped.setdefault(UUID(str(row[1])), []).append(row)

        replays: list[VerificationLifecycleReplay] = []
        for verification_id, chain_rows in grouped.items():
            events = tuple(
                VerificationLifecycleEvent(
                    event_id=UUID(str(row[0])),
                    verification_id=verification_id,
                    brief_id=UUID(str(row[2])),
                    tenant_id=str(row[3]) if row[3] is not None else None,
                    event_index=int(row[4]),
                    state=row[5],
                )
                for row in chain_rows
            )
            _validate_replay_chain(events)
            terminal_row = chain_rows[-1]
            verification_result = None
            outcome_id = None
            if terminal_row[5] not in {"submitted", "verifying"}:
                payload = terminal_row[6]
                if not isinstance(payload, dict):
                    raise ValueError("terminal verification lifecycle payload is malformed")
                verification_result = VerificationResult.from_payload(payload)
                if verification_result.outcome != terminal_row[5]:
                    raise ValueError(
                        "terminal verification lifecycle state conflicts with payload"
                    )
                if terminal_row[7] is None:
                    raise ValueError("terminal verification lifecycle event lacks outcome_id")
                outcome_id = UUID(str(terminal_row[7]))
            replays.append(
                VerificationLifecycleReplay(
                    verification_id=verification_id,
                    brief_id=brief_id,
                    tenant_id=tenant_id,
                    events=events,
                    verification_result=verification_result,
                    outcome_id=outcome_id,
                )
            )
        return tuple(replays)

    def _next_event(
        self,
        *,
        verification_id: UUID,
        tenant_id: str | None,
        expected_states: tuple[VerificationLifecycleState, ...],
        state: VerificationLifecycleState,
        source_artifact_ids: tuple[str, ...],
        verification_payload: dict | None,
        outcome_id: UUID | None,
    ) -> VerificationLifecycleEvent:
        chain = self._chain(verification_id)
        actual_states = tuple(event.state for event in chain)
        if actual_states != expected_states:
            raise ValueError(
                "verification lifecycle must be verifying before this transition"
            )
        first = chain[0]
        if first.tenant_id != tenant_id:
            raise ValueError("tenant_id does not match the verification lifecycle")
        event_index = len(chain) + 1
        return self._append(
            verification_id=verification_id,
            brief_id=first.brief_id,
            tenant_id=tenant_id,
            event_index=event_index,
            state=state,
            source_artifact_ids=source_artifact_ids,
            verification_payload=verification_payload,
            outcome_id=outcome_id,
        )

    def _chain(self, verification_id: UUID) -> tuple[VerificationLifecycleEvent, ...]:
        rows = self._conn.execute(
            """
            SELECT event_id, verification_id, brief_id, tenant_id, event_index, state
            FROM cortex_verification_lifecycle_events
            WHERE verification_id = %s
            ORDER BY event_index ASC
            FOR UPDATE
            """,
            (verification_id,),
        ).fetchall()
        if not rows:
            raise ValueError(f"verification lifecycle not found: {verification_id}")
        return tuple(
            VerificationLifecycleEvent(
                event_id=UUID(str(row[0])),
                verification_id=UUID(str(row[1])),
                brief_id=UUID(str(row[2])),
                tenant_id=str(row[3]) if row[3] is not None else None,
                event_index=int(row[4]),
                state=row[5],
            )
            for row in rows
        )

    def _stored_tenant(self, brief_id: UUID, tenant_id: str | None) -> str | None:
        row = self._conn.execute(
            "SELECT tenant_id FROM cortex_briefs WHERE brief_id = %s",
            (brief_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"brief_id not found: {brief_id}")
        stored_tenant = str(row[0]) if row[0] is not None else None
        if stored_tenant != tenant_id:
            raise ValueError("tenant_id does not match the brief")
        return stored_tenant

    def _append(
        self,
        *,
        verification_id: UUID,
        brief_id: UUID,
        tenant_id: str | None,
        event_index: int,
        state: VerificationLifecycleState,
        source_artifact_ids: tuple[str, ...],
        verification_payload: dict | None,
        outcome_id: UUID | None,
    ) -> VerificationLifecycleEvent:
        event_id = uuid4()
        self._conn.execute(
            """
            INSERT INTO cortex_verification_lifecycle_events (
                event_id, verification_id, brief_id, tenant_id, event_index, state,
                source_artifact_ids, verification_payload, outcome_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)
            """,
            (
                event_id,
                verification_id,
                brief_id,
                tenant_id,
                event_index,
                state,
                json.dumps(list(source_artifact_ids)),
                json.dumps(verification_payload) if verification_payload else None,
                outcome_id,
            ),
        )
        return VerificationLifecycleEvent(
            event_id=event_id,
            verification_id=verification_id,
            brief_id=brief_id,
            tenant_id=tenant_id,
            event_index=event_index,
            state=state,
        )
