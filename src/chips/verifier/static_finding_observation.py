"""Lossless boundary for externally observed static-analysis findings."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from chips.compiler.evidence import finding_evidence_id
from chips.verifier.adapters import finding_check
from chips.verifier.execution import VerificationArtifactWriter
from chips.verifier.observed_payload import freeze_json_payload


@dataclass(frozen=True)
class StaticFindingObservation:
    """One observed static-analysis result, never a CHIPS inference."""

    check_id: str
    is_present: bool | None
    payload: dict[str, Any]

    def __post_init__(self) -> None:
        if not self.check_id:
            raise ValueError("check_id is required")
        if self.is_present is not None and type(self.is_present) is not bool:
            raise ValueError("is_present must be a bool or None")
        object.__setattr__(
            self,
            "payload",
            freeze_json_payload(
                {
                    "finding_payload": freeze_json_payload(self.payload),
                    "is_present": self.is_present,
                }
            ),
        )

    @property
    def artifact_id(self) -> str:
        return finding_evidence_id(self.payload)

    @property
    def source_kind(self) -> str:
        return "static_finding"

    def check(self):
        return finding_check(
            check_id=self.check_id,
            source_artifact_ids=(self.artifact_id,),
            is_present=self.is_present,
        )


def persist_static_finding_observation(
    repository: VerificationArtifactWriter,
    *,
    tenant_id: str,
    observation: StaticFindingObservation,
) -> bool:
    """Persist only externally observed static-analysis evidence."""
    return repository.capture(
        tenant_id,
        observation.artifact_id,
        observation.source_kind,
        observation.payload,
    )
