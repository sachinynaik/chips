from __future__ import annotations

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from psycopg import sql

from chips.compiler.brief_evidence_bundle_repository import BriefEvidenceBundleRepository
from chips.compiler.evidence_bundle_persistence import evidence_bundle_to_payload
from chips.compiler.models import EvidenceBundle, EvidenceItem


def test_get_for_brief_loads_and_resolves_the_persisted_bundle() -> None:
    brief_id = uuid4()
    bundle = EvidenceBundle(
        bundle_id=brief_id,
        evidence=[EvidenceItem("find:abc", "finding", "finding", "lossless text")],
    )
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (evidence_bundle_to_payload(bundle),)

    loaded = BriefEvidenceBundleRepository(conn).get_for_brief(brief_id, tenant_id="tenant-x")

    assert loaded is not None
    assert loaded.by_id("find:abc") is not None
    query, params = conn.execute.call_args.args
    assert isinstance(query, sql.Composable)
    assert params == (str(brief_id), "tenant-x")


def test_get_for_brief_rejects_bundle_with_a_different_identity() -> None:
    bundle = EvidenceBundle(bundle_id=uuid4())
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (evidence_bundle_to_payload(bundle),)

    with pytest.raises(ValueError, match="identity"):
        BriefEvidenceBundleRepository(conn).get_for_brief(uuid4())
