"""Lossless boundary for externally observed trace-expectation results."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any

from chips.verifier.adapters import trace_check
from chips.verifier.observed_payload import freeze_json_payload
from chips.verifier.test_execution import VerificationArtifactWriter


@dataclass(frozen=True)
class TraceExpectationObservation:
    """One externally evaluated expectation over one trace identity."""

    check_id: str
    trace_id: str
    matched: bool | None
    payload: dict[str, Any]

    def __post_init__(self) -> None:
        if not self.check_id:
            raise ValueError("check_id is required")
        if not self.trace_id:
            raise ValueError("trace_id is required")
        if self.matched is not None and type(self.matched) is not bool:
            raise ValueError("matched must be a bool or None")
        # Evidence is content-addressed and may be persisted later. Freeze the
        # entire object graph before it crosses the external boundary.
        payload = freeze_json_payload(
            {
                "matched": self.matched,
                "trace_id": self.trace_id,
                "trace_payload": freeze_json_payload(self.payload),
            }
        )
        object.__setattr__(self, "payload", payload)

    @property
    def artifact_id(self) -> str:
        encoded = json.dumps(self.payload, sort_keys=True, separators=(",", ":"))
        return f"trace:{hashlib.sha256(encoded.encode()).hexdigest()}"

    @property
    def source_kind(self) -> str:
        return "trace_expectation"

    def check(self):
        return trace_check(
            check_id=self.check_id,
            source_artifact_ids=(self.artifact_id,),
            matched=self.matched,
        )


def persist_trace_observation(
    repository: VerificationArtifactWriter,
    *,
    tenant_id: str,
    observation: TraceExpectationObservation,
) -> bool:
    """Persist only observed trace data; never synthesize a match."""
    return repository.capture(
        tenant_id,
        observation.artifact_id,
        observation.source_kind,
        observation.payload,
    )
