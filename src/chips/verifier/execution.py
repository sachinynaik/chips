"""Compose externally observed verifier checks without judging their evidence."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Protocol

from chips.compiler.verification import VerificationCheck, VerificationResult


class VerificationObservation(Protocol):
    """An external observation that can deterministically produce one check."""

    def check(self) -> VerificationCheck:
        """Translate the observed source state without inference."""


class VerificationArtifactWriter(Protocol):
    """Append-only destination for lossless external evidence."""

    def capture(
        self,
        tenant_id: str,
        artifact_id: str,
        source_kind: str,
        payload: Mapping[str, Any],
    ) -> bool:
        """Persist an artifact or accept an exact immutable retry."""


class PersistableVerificationObservation(VerificationObservation, Protocol):
    """An observed check with the lossless source needed to support it."""

    @property
    def artifact_id(self) -> str:
        """Return the stable identity of the lossless observation."""

    @property
    def source_kind(self) -> str:
        """Return the externally observed source category."""

    @property
    def payload(self) -> Mapping[str, Any]:
        """Return immutable lossless external evidence."""


def assemble_verification_result(
    observations: Iterable[VerificationObservation],
    *,
    execution_metadata: Mapping[str, str] | None = None,
) -> VerificationResult:
    """Build the canonical result from externally observed checks only.

    An empty observation set intentionally becomes ``verification_unavailable``
    through :meth:`VerificationResult.from_checks`; it is never treated as a
    passing verification.
    """
    return VerificationResult.from_checks(
        tuple(observation.check() for observation in observations),
        execution_metadata=execution_metadata,
    )


def _require_result_citations_are_captured(
    result: VerificationResult,
    observations: tuple[PersistableVerificationObservation, ...],
) -> None:
    """Reject a result that would cite evidence this call did not persist."""
    captured_ids = {observation.artifact_id for observation in observations}
    cited_ids = {
        artifact_id
        for check in result.checks
        for artifact_id in check.source_artifact_ids
    }
    if not cited_ids.issubset(captured_ids):
        raise ValueError("verification result cites uncaptured artifacts")


def capture_and_assemble_verification_result(
    artifact_writer: VerificationArtifactWriter,
    *,
    tenant_id: str,
    observations: Iterable[PersistableVerificationObservation],
    execution_metadata: Mapping[str, str] | None = None,
) -> VerificationResult:
    """Persist external observations, then assemble their canonical result.

    Partial artifact persistence is safe: artifacts are append-only and exact
    retries are idempotent. A failing persistence call prevents result assembly
    so no outcome can cite an unresolved source.
    """
    if not tenant_id:
        raise ValueError("tenant_id is required")
    captured = tuple(observations)
    # Validate the complete deterministic result before append-only writes. Invalid
    # observations must not leave artifacts which no valid outcome can cite.
    result = assemble_verification_result(
        captured,
        execution_metadata=execution_metadata,
    )
    _require_result_citations_are_captured(result, captured)
    for observation in captured:
        artifact_writer.capture(
            tenant_id,
            observation.artifact_id,
            observation.source_kind,
            observation.payload,
        )
    return result
