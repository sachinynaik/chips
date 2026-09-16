"""Pure, human-adjudicated measurement for shadow-only gate labels."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

ShadowVerifierOutcome = Literal["good", "bad", "unknown"]
ShadowReferenceOutcome = Literal["good", "bad"]


@dataclass(frozen=True, slots=True)
class ShadowGateAdjudication:
    """One human reference label for a persisted shadow verifier decision."""

    decision_id: UUID
    verifier_outcome: ShadowVerifierOutcome
    reference_outcome: ShadowReferenceOutcome

    def __post_init__(self) -> None:
        if self.verifier_outcome not in {"good", "bad", "unknown"}:
            raise ValueError(f"unsupported verifier outcome: {self.verifier_outcome!r}")
        if self.reference_outcome not in {"good", "bad"}:
            raise ValueError(f"unsupported reference outcome: {self.reference_outcome!r}")


@dataclass(frozen=True, slots=True)
class ShadowGateMetrics:
    reviewed_decisions: int
    true_positives: int
    false_positives: int
    true_negatives: int
    false_negatives: int
    excluded_unknown: int
    excluded_contested: int
    false_positive_rate: float | None
    false_negative_rate: float | None


def measure_shadow_gate(adjudications: list[ShadowGateAdjudication]) -> ShadowGateMetrics:
    """Measure a `bad` prediction against unanimous human reference labels."""
    by_decision: dict[UUID, list[ShadowGateAdjudication]] = defaultdict(list)
    for adjudication in adjudications:
        by_decision[adjudication.decision_id].append(adjudication)

    true_positives = false_positives = true_negatives = false_negatives = 0
    excluded_unknown = excluded_contested = 0
    for entries in by_decision.values():
        verifier_outcomes = {entry.verifier_outcome for entry in entries}
        reference_outcomes = {entry.reference_outcome for entry in entries}
        if verifier_outcomes == {"unknown"}:
            excluded_unknown += 1
            continue
        if len(verifier_outcomes) != 1 or len(reference_outcomes) != 1:
            excluded_contested += 1
            continue
        verifier_outcome = next(iter(verifier_outcomes))
        reference_outcome = next(iter(reference_outcomes))
        if verifier_outcome == "bad" and reference_outcome == "bad":
            true_positives += 1
        elif verifier_outcome == "bad":
            false_positives += 1
        elif reference_outcome == "bad":
            false_negatives += 1
        else:
            true_negatives += 1

    bad_reference_count = true_positives + false_negatives
    good_reference_count = true_negatives + false_positives
    return ShadowGateMetrics(
        reviewed_decisions=true_positives + false_positives + true_negatives + false_negatives,
        true_positives=true_positives,
        false_positives=false_positives,
        true_negatives=true_negatives,
        false_negatives=false_negatives,
        excluded_unknown=excluded_unknown,
        excluded_contested=excluded_contested,
        false_positive_rate=(false_positives / good_reference_count)
        if good_reference_count
        else None,
        false_negative_rate=(false_negatives / bad_reference_count)
        if bad_reference_count
        else None,
    )
