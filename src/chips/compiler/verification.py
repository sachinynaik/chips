"""Pure, lossless-provenance verification outcome contracts."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any, Callable, Literal, Mapping, Sequence


VerificationCheckKind = Literal["test", "rule", "finding", "trace"]
VerificationCheckStatus = Literal["passed", "failed", "unavailable"]
VerificationOutcome = Literal[
    "accepted",
    "rejected",
    "inconclusive",
    "verification_unavailable",
]
VERIFICATION_SCHEMA_VERSION = 3


@dataclass(frozen=True)
class VerificationCheck:
    """One deterministic check with source-artifact provenance."""

    check_id: str
    kind: VerificationCheckKind
    status: VerificationCheckStatus
    source_artifact_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.check_id, str) or not self.check_id:
            raise ValueError("check_id is required")
        if self.kind not in {"test", "rule", "finding", "trace"}:
            raise ValueError(f"unknown kind: {self.kind}")
        if self.status not in {"passed", "failed", "unavailable"}:
            raise ValueError(f"unknown status: {self.status}")
        if not isinstance(self.source_artifact_ids, tuple):
            raise ValueError("source_artifact_ids must be a tuple")
        if not self.source_artifact_ids or any(
            not isinstance(artifact_id, str) or not artifact_id
            for artifact_id in self.source_artifact_ids
        ):
            raise ValueError("source_artifact_ids must contain stable lossless artifact IDs")
        if len(self.source_artifact_ids) != len(set(self.source_artifact_ids)):
            raise ValueError("source_artifact_ids must be unique")
        object.__setattr__(
            self,
            "source_artifact_ids",
            tuple(sorted(self.source_artifact_ids)),
        )


@dataclass(frozen=True)
class VerificationResult:
    """A deterministic verifier result, never an LLM judgment."""

    outcome: VerificationOutcome
    checks: tuple[VerificationCheck, ...]
    execution_metadata: tuple[tuple[str, str], ...] = ()
    failure_signature: str | None = None

    def __post_init__(self) -> None:
        expected_outcome = self._outcome_for(self.checks)
        if self.outcome != expected_outcome:
            raise ValueError(
                f"verification outcome {self.outcome!r} conflicts with checks; "
                f"expected {expected_outcome!r}"
            )
        check_ids = [check.check_id for check in self.checks]
        if len(check_ids) != len(set(check_ids)):
            raise ValueError("verification check IDs must be unique")
        if tuple(sorted(self.checks, key=lambda check: check.check_id)) != self.checks:
            raise ValueError("verification checks must use canonical check order")
        if tuple(sorted(self.execution_metadata)) != self.execution_metadata:
            raise ValueError("execution_metadata must be canonical key/value pairs")
        if any(
            not isinstance(key, str)
            or not key
            or not isinstance(value, str)
            for key, value in self.execution_metadata
        ):
            raise ValueError("execution_metadata must contain nonempty string keys and values")
        metadata_keys = [key for key, _ in self.execution_metadata]
        if len(metadata_keys) != len(set(metadata_keys)):
            raise ValueError("execution_metadata keys must be unique")
        expected_signature = self._failure_signature(self.checks)
        if self.failure_signature != expected_signature:
            raise ValueError("failure_signature conflicts with deterministic checks")

    @classmethod
    def from_checks(
        cls,
        checks: Sequence[VerificationCheck],
        *,
        execution_metadata: Mapping[str, str] | None = None,
    ) -> "VerificationResult":
        immutable_checks = tuple(sorted(checks, key=lambda check: check.check_id))
        metadata = tuple(sorted((execution_metadata or {}).items()))
        return cls(
            cls._outcome_for(immutable_checks),
            immutable_checks,
            execution_metadata=metadata,
            failure_signature=cls._failure_signature(immutable_checks),
        )

    def to_payload(self) -> dict[str, Any]:
        """Return the stable JSON shape used for durable verification evidence."""

        return {
            "schema_version": VERIFICATION_SCHEMA_VERSION,
            "outcome": self.outcome,
            "execution_metadata": dict(self.execution_metadata),
            "failure_signature": self.failure_signature,
            "checks": [
                {
                    "check_id": check.check_id,
                    "kind": check.kind,
                    "status": check.status,
                    "source_artifact_ids": list(check.source_artifact_ids),
                }
                for check in self.checks
            ],
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "VerificationResult":
        schema_version = payload.get("schema_version")
        if schema_version not in {1, 2, VERIFICATION_SCHEMA_VERSION}:
            raise ValueError("unsupported verification schema_version")
        raw_checks = payload.get("checks")
        if not isinstance(raw_checks, list):
            raise ValueError("verification checks must be a list")
        checks: list[VerificationCheck] = []
        for raw_check in raw_checks:
            if not isinstance(raw_check, Mapping):
                raise ValueError("verification check must be an object")
            source_artifact_ids = raw_check.get("source_artifact_ids")
            if not isinstance(source_artifact_ids, list) or not all(
                isinstance(artifact_id, str) for artifact_id in source_artifact_ids
            ):
                raise ValueError("source_artifact_ids must be a list of strings")
            checks.append(
                VerificationCheck(
                    check_id=raw_check.get("check_id", ""),
                    kind=raw_check.get("kind", ""),  # type: ignore[arg-type]
                    status=raw_check.get("status", ""),  # type: ignore[arg-type]
                    source_artifact_ids=tuple(source_artifact_ids),
                )
            )
        metadata: Mapping[str, str] = {}
        if schema_version in {2, VERIFICATION_SCHEMA_VERSION}:
            raw_metadata = payload.get("execution_metadata")
            if not isinstance(raw_metadata, Mapping) or not all(
                isinstance(key, str) and isinstance(value, str)
                for key, value in raw_metadata.items()
            ):
                raise ValueError("execution_metadata must be an object of strings")
            metadata = raw_metadata
        result = cls.from_checks(checks, execution_metadata=metadata)
        if payload.get("outcome") != result.outcome:
            raise ValueError("verification payload outcome conflicts with checks")
        if schema_version in {2, VERIFICATION_SCHEMA_VERSION}:
            expected_signature = (
                cls._failure_signature_v2(result.checks)
                if schema_version == 2
                else result.failure_signature
            )
            if payload.get("failure_signature") != expected_signature:
                raise ValueError("verification payload failure_signature conflicts with checks")
        return result

    @staticmethod
    def _outcome_for(checks: tuple[VerificationCheck, ...]) -> VerificationOutcome:
        if not checks:
            return "verification_unavailable"
        if any(check.status == "failed" for check in checks):
            return "rejected"
        if any(check.status == "unavailable" for check in checks):
            return "inconclusive"
        return "accepted"

    @staticmethod
    def _failure_signature(checks: tuple[VerificationCheck, ...]) -> str | None:
        failed = [
            {
                "check_id": check.check_id,
                "kind": check.kind,
                "source_artifact_ids": check.source_artifact_ids,
            }
            for check in checks
            if check.status == "failed"
        ]
        if not failed:
            return None
        canonical = json.dumps(failed, separators=(",", ":"), sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _failure_signature_v2(checks: tuple[VerificationCheck, ...]) -> str | None:
        failed = [
            {
                "check_id": check.check_id,
                "source_artifact_ids": check.source_artifact_ids,
            }
            for check in checks
            if check.status == "failed"
        ]
        if not failed:
            return None
        canonical = json.dumps(failed, separators=(",", ":"), sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_source_artifacts(
    result: VerificationResult,
    resolve_artifact: Callable[[str], object | None],
) -> None:
    """Fail closed unless every verifier citation resolves to a lossless artifact."""

    for check in result.checks:
        for artifact_id in check.source_artifact_ids:
            if resolve_artifact(artifact_id) is None:
                raise ValueError(
                    f"verification check {check.check_id!r} cites unresolved artifact "
                    f"{artifact_id!r}"
                )


# Owner ruling 2026-11-30: only verification CHIPS itself attests may feed the
# learning loop. Client-submitted results (MCP submit_verification_result) carry
# client-chosen check statuses, so the attestation marker is stripped on entry.
ATTESTED_BY_KEY = "attested_by"
ATTESTED_BY_VERIFIER = "chips-verifier"


def is_chips_attested(result: VerificationResult) -> bool:
    return dict(result.execution_metadata).get(ATTESTED_BY_KEY) == ATTESTED_BY_VERIFIER


def without_attestation(result: VerificationResult) -> VerificationResult:
    """Drop any attestation a client supplied; CHIPS-side producers add their own."""
    if ATTESTED_BY_KEY not in dict(result.execution_metadata):
        return result
    return VerificationResult.from_checks(
        result.checks,
        execution_metadata={k: v for k, v in result.execution_metadata if k != ATTESTED_BY_KEY},
    )
