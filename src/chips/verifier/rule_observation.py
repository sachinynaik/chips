"""Lossless boundary for externally evaluated deterministic rules."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any

from chips.verifier.adapters import rule_check
from chips.verifier.observed_payload import freeze_json_payload
from chips.verifier.test_execution import VerificationArtifactWriter


@dataclass(frozen=True)
class RuleEvaluationObservation:
    """One externally evaluated rule result, never a CHIPS inference."""

    check_id: str
    rule_id: str
    satisfied: bool | None
    payload: dict[str, Any]

    def __post_init__(self) -> None:
        if not self.check_id:
            raise ValueError("check_id is required")
        if not self.rule_id:
            raise ValueError("rule_id is required")
        if self.satisfied is not None and type(self.satisfied) is not bool:
            raise ValueError("satisfied must be a bool or None")
        # Evidence is content-addressed and may be persisted later. Freeze the
        # entire object graph before it crosses the external boundary.
        frozen_rule_payload = freeze_json_payload(self.payload)
        object.__setattr__(
            self,
            "payload",
            freeze_json_payload(
                {
                    "rule_id": self.rule_id,
                    "rule_payload": frozen_rule_payload,
                    "satisfied": self.satisfied,
                }
            ),
        )

    @property
    def artifact_id(self) -> str:
        encoded = json.dumps(self.payload, sort_keys=True, separators=(",", ":"))
        return f"rule:{hashlib.sha256(encoded.encode()).hexdigest()}"

    @property
    def source_kind(self) -> str:
        return "rule_evaluation"

    def check(self):
        return rule_check(
            check_id=self.check_id,
            source_artifact_ids=(self.artifact_id,),
            satisfied=self.satisfied,
        )


def persist_rule_observation(
    repository: VerificationArtifactWriter,
    *,
    tenant_id: str,
    observation: RuleEvaluationObservation,
) -> bool:
    """Persist only externally supplied rule evidence."""
    return repository.capture(
        tenant_id,
        observation.artifact_id,
        observation.source_kind,
        observation.payload,
    )
