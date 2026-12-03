from __future__ import annotations

from uuid import uuid4

import pytest

from chips.compiler.evidence_bundle_persistence import (
    evidence_bundle_from_payload,
    evidence_bundle_to_payload,
)
from chips.compiler.models import EvidenceBundle, EvidenceItem


def test_evidence_bundle_payload_round_trips_lossless_items() -> None:
    bundle = EvidenceBundle(
        bundle_id=uuid4(),
        constraints=[
            EvidenceItem(
                evidence_id="con:1",
                kind="constraint",
                label="payment invariant",
                text="Payment must precede inventory.",
                weight=1.0,
                constraint_kind="invariant",
                target={"symbol": "process_payment"},
                refs={"source_ref": "rule:payment"},
            )
        ],
        evidence=[
            EvidenceItem(
                evidence_id="find:abc123",
                kind="finding",
                label="race finding",
                text="Concurrent checkout path.",
                weight=0.8,
                refs={"path": "src/checkout.py"},
            )
        ],
    )

    assert evidence_bundle_from_payload(evidence_bundle_to_payload(bundle)) == bundle


def test_evidence_bundle_payload_rejects_duplicate_ids_across_layers() -> None:
    bundle_id = uuid4()
    payload = {
        "schema_version": 1,
        "bundle_id": str(bundle_id),
        "constraints": [
            {"evidence_id": "con:1", "kind": "constraint", "label": "a", "text": "a"}
        ],
        "evidence": [
            {"evidence_id": "con:1", "kind": "finding", "label": "b", "text": "b"}
        ],
    }

    with pytest.raises(ValueError, match="unique"):
        evidence_bundle_from_payload(payload)
