from __future__ import annotations

from uuid import uuid4

import pytest

from chips.compiler.verification import VerificationCheck, VerificationResult
from chips.verifier.lifecycle_repository import VerificationLifecycleRepository


class _LifecycleRowsConnection:
    def __init__(self, rows: list[tuple[object, ...]]) -> None:
        self._rows = rows

    def execute(self, _query: str, _params: tuple[object, ...]):
        return self

    def fetchall(self) -> list[tuple[object, ...]]:
        return self._rows


def test_verification_lifecycle_replay_rejects_terminal_successor():
    brief_id = uuid4()
    verification_id = uuid4()
    outcome_id = uuid4()
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="focused-test",
                kind="test",
                status="passed",
                source_artifact_ids=("find:source",),
            )
        ]
    )
    rows = [
        (uuid4(), verification_id, brief_id, None, 1, "submitted", None, None),
        (uuid4(), verification_id, brief_id, None, 2, "verifying", None, None),
        (
            uuid4(),
            verification_id,
            brief_id,
            None,
            3,
            "accepted",
            verification.to_payload(),
            outcome_id,
        ),
        (uuid4(), verification_id, brief_id, None, 4, "verifying", None, None),
    ]

    repository = VerificationLifecycleRepository(_LifecycleRowsConnection(rows))

    with pytest.raises(ValueError, match="terminal state must be last"):
        repository.get_for_brief(brief_id=brief_id, tenant_id=None)


@pytest.mark.parametrize(
    ("rows", "error"),
    [
        (
            [(1, "submitted"), (3, "verifying"), (4, "accepted")],
            "event indices must be contiguous",
        ),
        (
            [(1, "verifying"), (2, "verifying"), (3, "accepted")],
            "must begin with submitted",
        ),
        (
            [(1, "submitted"), (2, "accepted")],
            "must be verifying before terminal state",
        ),
        (
            [(1, "submitted"), (2, "verifying")],
            "exactly one terminal state",
        ),
        (
            [
                (1, "submitted"),
                (2, "verifying"),
                (3, "accepted"),
                (4, "rejected"),
            ],
            "exactly one terminal state",
        ),
    ],
)
def test_verification_lifecycle_replay_rejects_corrupt_chain_shape(rows, error):
    brief_id = uuid4()
    verification_id = uuid4()
    outcome_id = uuid4()
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="focused-test",
                kind="test",
                status="passed",
                source_artifact_ids=("find:source",),
            )
        ]
    )
    persisted_rows = [
        (
            uuid4(),
            verification_id,
            brief_id,
            None,
            event_index,
            state,
            verification.to_payload() if state == "accepted" else None,
            outcome_id if state == "accepted" else None,
        )
        for event_index, state in rows
    ]
    repository = VerificationLifecycleRepository(_LifecycleRowsConnection(persisted_rows))

    with pytest.raises(ValueError, match=error):
        repository.get_for_brief(brief_id=brief_id, tenant_id=None)
