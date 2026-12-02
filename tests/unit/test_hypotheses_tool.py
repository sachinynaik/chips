from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from uuid import UUID, uuid4

from chips.compiler.models import QueuedConstraintCandidate
from chips.mcp.tools.hypotheses import (
    get_constraint_candidates,
    review_constraint_candidate,
    submit_hypotheses,
)


def _bundle_wire() -> dict:
    bid = uuid4()
    return {
        "bundle_id": str(bid),
        "constraints": [
            {
                "evidence_id": "con:1",
                "kind": "constraint",
                "label": "Invariant lock",
                "text": "INVARIANT: preserve lock order",
                "weight": 1.0,
                "constraint_kind": "invariant",
                "target": {"path": "src/pay.py", "symbol": "checkout.pay"},
                "refs": {"source_ref": "policy:checkout"},
            }
        ],
        "evidence": [
            {
                "evidence_id": "mem:1",
                "kind": "memory",
                "label": "Prior race",
                "text": "A prior race happened in checkout.",
                "weight": 2.0,
                "constraint_kind": None,
                "target": {},
                "refs": {},
            },
            {
                "evidence_id": "find:fragility123",
                "kind": "finding",
                "label": "Fragility",
                "text": "Fragility: defect-linked churn is elevated.",
                "weight": 1.0,
                "constraint_kind": None,
                "target": {},
                "refs": {},
            },
        ],
    }


def _hypothesis(hid: str, **overrides) -> dict:
    payload = {
        "hypothesis_id": hid,
        "claim": f"claim {hid}",
        "mechanism": f"mechanism {hid}",
        "cited_evidence": ["mem:1"],
        "touched_paths": [],
        "touched_symbols": [],
        "declared_violations": [],
        "predicted_checks": [],
        "rank_hint": None,
    }
    payload.update(overrides)
    return payload


def test_submit_hypotheses_ranks_and_surfaces_contract_violations():
    result = submit_hypotheses(
        evidence_bundle=_bundle_wire(),
        hypotheses=[
            _hypothesis("weak", cited_evidence=["ghost:1"]),
            _hypothesis("strong", cited_evidence=["mem:1", "find:fragility123"]),
        ],
        tenant_id="tenant-x",
    )

    assert result["bundle_id"]
    assert [h["hypothesis_id"] for h in result["ranked_hypotheses"]] == ["strong", "weak"]
    assert result["ranked_hypotheses"][0]["coverage"] == 3.0
    assert result["ranked_hypotheses"][0]["violations"] == []
    assert result["ranked_hypotheses"][1]["violations"] == [
        {"kind": "unknown_evidence_id", "detail": "ghost:1"}
    ]
    assert result["constraint_candidates"] == []
    assert result["unknown_rejected_hypothesis_ids"] == []


def test_submit_hypotheses_emits_constraint_candidate_for_rejected_hypothesis():
    result = submit_hypotheses(
        evidence_bundle=_bundle_wire(),
        hypotheses=[
            _hypothesis(
                "h1",
                cited_evidence=["mem:1", "con:1"],
                touched_paths=["src/pay.py"],
                touched_symbols=["checkout.pay"],
            )
        ],
        rejected_hypothesis_ids=["h1"],
        scope="checkout",
        tenant_id="tenant-x",
    )

    assert len(result["constraint_candidates"]) == 1
    candidate = result["constraint_candidates"][0]
    assert candidate["source_hypothesis_id"] == "h1"
    assert candidate["tenant_id"] == "tenant-x"
    assert candidate["scope"] == "checkout"
    assert candidate["proposed_kind"] == "known_issue"
    assert candidate["proposed_target"] == {
        "path": "src/pay.py",
        "symbol": "checkout.pay",
    }


def test_submit_hypotheses_surfaces_unknown_rejected_ids_and_ignores_them():
    result = submit_hypotheses(
        evidence_bundle=_bundle_wire(),
        hypotheses=[_hypothesis("known")],
        rejected_hypothesis_ids=["known", "missing"],
    )

    assert [c["source_hypothesis_id"] for c in result["constraint_candidates"]] == ["known"]
    assert result["unknown_rejected_hypothesis_ids"] == ["missing"]


def test_submit_hypotheses_uses_empty_target_when_rejected_hypothesis_touches_many_items():
    result = submit_hypotheses(
        evidence_bundle=_bundle_wire(),
        hypotheses=[
            _hypothesis(
                "h1",
                touched_paths=["a.py", "b.py"],
                touched_symbols=["A.run", "B.run"],
            )
        ],
        rejected_hypothesis_ids=["h1"],
    )

    assert result["constraint_candidates"][0]["proposed_target"] == {}


def test_submit_hypotheses_persists_ranked_hypotheses_when_conn_present(monkeypatch):
    persisted = []

    class FakeBriefHypothesisRepo:
        def __init__(self, conn):
            self.conn = conn

        def replace_for_brief(
            self,
            *,
            brief_id,
            tenant_id,
            ranked_hypotheses,
        ):
            persisted.append(
                {
                    "brief_id": brief_id,
                    "tenant_id": tenant_id,
                    "ranked_hypotheses": ranked_hypotheses,
                }
            )

    monkeypatch.setattr(
        "chips.mcp.tools.hypotheses.BriefHypothesisRepository",
        FakeBriefHypothesisRepo,
    )
    # Legacy brief without a persisted bundle: the wire bundle is used as sent.
    monkeypatch.setattr(
        "chips.mcp.tools.hypotheses.BriefEvidenceBundleRepository",
        lambda conn: MagicMock(get_for_brief=lambda *a, **k: None),
    )

    bundle = _bundle_wire()
    result = submit_hypotheses(
        evidence_bundle=bundle,
        hypotheses=[_hypothesis("strong"), _hypothesis("weak", cited_evidence=["ghost:1"])],
        tenant_id="tenant-x",
        conn=object(),
    )

    assert [h["hypothesis_id"] for h in persisted[0]["ranked_hypotheses"]] == ["strong", "weak"]
    assert persisted[0]["brief_id"] == UUID(bundle["bundle_id"])
    assert persisted[0]["tenant_id"] == "tenant-x"
    assert result["ranked_hypotheses"][0]["hypothesis_id"] == "strong"


def test_get_constraint_candidates_surfaces_source_verifier_outcome(monkeypatch):
    candidate = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="avoid bypassing lock",
        mechanism="race on checkout path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="h1",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py"},
        status="pending",
        created_at=datetime.now(timezone.utc),
        source_verifier_outcome={
            "status": "bad",
            "reason": "reverted_or_hotfixed_within_window",
        },
    )

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def list(self, **kwargs):
            return [candidate]

    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeRepo)

    result = get_constraint_candidates(object(), tenant_id="tenant-x")

    assert result["status"] == "ok"
    assert result["candidates"][0]["source_verifier_outcome"] == {
        "status": "bad",
        "reason": "reverted_or_hotfixed_within_window",
    }
    assert result["candidates"][0]["promotion_readiness"] == "ready"
    assert result["workflow_budget_summary"]["target_pending_age_seconds"] == 86400
    assert result["workflow_budget_summary"]["target_review_latency_seconds"] == 86400
    assert result["workflow_budget_summary"]["within_budget"] is True


def test_get_constraint_candidates_passes_verifier_status_filter(monkeypatch):
    calls = []

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def list(self, **kwargs):
            calls.append(kwargs)
            return []

    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeRepo)

    get_constraint_candidates(
        object(),
        tenant_id="tenant-x",
        verifier_status="bad",
    )

    assert calls == [
        {"scope": None, "status": "pending", "tenant_id": "tenant-x", "verifier_status": "bad"}
    ]


def test_review_constraint_candidate_auto_promotes_when_constraint_id_not_supplied(monkeypatch):
    conn = MagicMock()
    candidate = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="avoid bypassing lock",
        mechanism="race on checkout path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="h1",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py"},
        status="pending",
        created_at=datetime.now(timezone.utc),
    )
    promoted_constraint_id = uuid4()
    review_calls = []
    add_calls = []

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def get(self, cid, *, tenant_id=None):
            assert cid == candidate.id
            assert tenant_id == "tenant-x"
            return candidate

        def review(self, cid, **kwargs):
            review_calls.append((cid, kwargs))
            return True

    class FakeConstraintRepo:
        def __init__(self, conn):
            self.conn = conn

        def add_with_status(self, **kwargs):
            add_calls.append(kwargs)
            return promoted_constraint_id, True

    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeRepo)
    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintRepository", FakeConstraintRepo)

    result = review_constraint_candidate(
        conn,
        candidate_id=str(candidate.id),
        resolution="promoted",
        tenant_id="tenant-x",
    )

    assert result == {
        "status": "ok",
        "candidate_id": str(candidate.id),
        "reviewed": True,
        "resolution": "promoted",
        "promoted_constraint_id": str(promoted_constraint_id),
        "created_constraint": True,
        "promotion_readiness": "hold",
    }
    assert add_calls == [
        {
            "scope_pattern": "checkout",
            "kind": "known_issue",
            "text": "avoid bypassing lock",
            "reason": "race on checkout path",
            "source_kind": "constraint_candidate",
            "source_ref": f"candidate:{candidate.id}",
            "target": {"path": "src/pay.py"},
            "tenant_id": "tenant-x",
            "commit": False,
        }
    ]
    assert review_calls == [
        (
            candidate.id,
            {
                "resolution": "promoted",
                "promoted_constraint_id": promoted_constraint_id,
                "tenant_id": "tenant-x",
                "commit": False,
            },
        )
    ]
    conn.commit.assert_called_once()
    conn.rollback.assert_not_called()


@pytest.mark.parametrize("scope", [None, "", "   "])
def test_review_constraint_candidate_refuses_to_auto_promote_an_unscoped_candidate(
    monkeypatch, scope
):
    # V10: an unscoped candidate used to become a global ("*") constraint.
    conn = MagicMock()
    candidate = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope=scope,
        claim="avoid bypassing lock",
        mechanism="race on checkout path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="h1",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py"},
        status="pending",
        created_at=datetime.now(timezone.utc),
    )
    add_calls = []

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def get(self, cid, *, tenant_id=None):
            return candidate

        def review(self, cid, **kwargs):
            raise AssertionError("an unscoped candidate must not be reviewed as promoted")

    class FakeConstraintRepo:
        def __init__(self, conn):
            self.conn = conn

        def add_with_status(self, **kwargs):
            add_calls.append(kwargs)
            return uuid4(), True

    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeRepo)
    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintRepository", FakeConstraintRepo)

    with pytest.raises(ValueError, match="unscoped candidate"):
        review_constraint_candidate(
            conn,
            candidate_id=str(candidate.id),
            resolution="promoted",
            tenant_id="tenant-x",
        )

    assert add_calls == []
    conn.commit.assert_not_called()


def test_review_constraint_candidate_rejects_an_unverified_external_constraint_id(
    monkeypatch,
):
    conn = MagicMock()
    candidate = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="avoid bypassing lock",
        mechanism="race on checkout path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="h1",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py"},
        status="pending",
        created_at=datetime.now(timezone.utc),
    )

    class FakeCandidateRepo:
        def __init__(self, conn):
            self.conn = conn

        def get(self, cid, *, tenant_id=None):
            return candidate

        def review(self, *args, **kwargs):
            raise AssertionError("an unverified constraint must not promote a candidate")

    class FakeConstraintRepo:
        def __init__(self, conn):
            self.conn = conn

        def get_active(self, constraint_id, *, tenant_id=None, for_update=False):
            assert tenant_id == "tenant-x"
            assert for_update is True
            return None

    monkeypatch.setattr(
        "chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeCandidateRepo
    )
    monkeypatch.setattr(
        "chips.mcp.tools.hypotheses.ConstraintRepository", FakeConstraintRepo
    )

    with pytest.raises(ValueError, match="active constraint"):
        review_constraint_candidate(
            conn,
            candidate_id=str(candidate.id),
            resolution="promoted",
            promoted_constraint_id=str(uuid4()),
            tenant_id="tenant-x",
        )

    conn.commit.assert_not_called()
    conn.rollback.assert_called_once()


def test_review_constraint_candidate_accepts_an_active_tenant_scoped_constraint_id(
    monkeypatch,
):
    conn = MagicMock()
    candidate = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="avoid bypassing lock",
        mechanism="race on checkout path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="h1",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py"},
        status="pending",
        created_at=datetime.now(timezone.utc),
    )
    constraint_id = uuid4()
    review_calls = []

    class FakeCandidateRepo:
        def __init__(self, conn):
            self.conn = conn

        def get(self, cid, *, tenant_id=None):
            return candidate

        def review(self, cid, **kwargs):
            review_calls.append((cid, kwargs))
            return True

    class FakeConstraintRepo:
        def __init__(self, conn):
            self.conn = conn

        def get_active(self, linked_id, *, tenant_id=None, for_update=False):
            assert linked_id == constraint_id
            assert tenant_id == "tenant-x"
            assert for_update is True
            return object()

    monkeypatch.setattr(
        "chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeCandidateRepo
    )
    monkeypatch.setattr(
        "chips.mcp.tools.hypotheses.ConstraintRepository", FakeConstraintRepo
    )

    result = review_constraint_candidate(
        conn,
        candidate_id=str(candidate.id),
        resolution="promoted",
        promoted_constraint_id=str(constraint_id),
        tenant_id="tenant-x",
    )

    assert result["status"] == "ok"
    assert result["reviewed"] is True
    assert result["promoted_constraint_id"] == str(constraint_id)
    assert review_calls == [
        (
            candidate.id,
                {
                    "resolution": "promoted",
                    "promoted_constraint_id": constraint_id,
                    "tenant_id": "tenant-x",
                    "commit": False,
                },
        )
    ]
    conn.commit.assert_called_once()


def test_review_constraint_candidate_promotion_is_advisory_when_verifier_says_do_not_promote(
    monkeypatch,
):
    """Owner ruling 2026-11-30: the shadow verifier label is advice, never a block."""
    conn = MagicMock()
    candidate = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="avoid bypassing lock",
        mechanism="race on checkout path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="h1",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py"},
        status="pending",
        created_at=datetime.now(timezone.utc),
        source_verifier_outcome={"status": "good", "reason": "stable_through_window"},
    )

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def get(self, cid, *, tenant_id=None):
            assert cid == candidate.id
            assert tenant_id == "tenant-x"
            return candidate

        def review(self, cid, **kwargs):
            return True

    created = uuid4()

    class FakeConstraintRepo:
        def __init__(self, conn):
            self.conn = conn

        def add_with_status(self, **kwargs):
            return created, True

    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeRepo)
    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintRepository", FakeConstraintRepo)

    result = review_constraint_candidate(
        conn,
        candidate_id=str(candidate.id),
        resolution="promoted",
        tenant_id="tenant-x",
    )

    assert result == {
        "status": "ok",
        "candidate_id": str(candidate.id),
        "reviewed": True,
        "resolution": "promoted",
        "promoted_constraint_id": str(created),
        "created_constraint": True,
        "promotion_readiness": "do_not_promote",
    }
    conn.commit.assert_called_once()


def test_review_constraint_candidate_reports_existing_constraint_when_dedup_reuses_row(monkeypatch):
    conn = MagicMock()
    candidate = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="avoid bypassing lock",
        mechanism="race on checkout path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="h1",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py"},
        status="pending",
        created_at=datetime.now(timezone.utc),
    )
    reused_constraint_id = uuid4()

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def get(self, cid, *, tenant_id=None):
            return candidate

        def review(self, cid, **kwargs):
            return True

    class FakeConstraintRepo:
        def __init__(self, conn):
            self.conn = conn

        def add_with_status(self, **kwargs):
            return reused_constraint_id, False

    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeRepo)
    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintRepository", FakeConstraintRepo)

    result = review_constraint_candidate(
        conn,
        candidate_id=str(candidate.id),
        resolution="promoted",
        tenant_id="tenant-x",
    )

    assert result["promoted_constraint_id"] == str(reused_constraint_id)
    assert result["created_constraint"] is False
    assert result["promotion_readiness"] == "hold"
    conn.commit.assert_called_once()
    conn.rollback.assert_not_called()


def test_review_constraint_candidate_does_not_promote_non_pending_candidate(monkeypatch):
    conn = MagicMock()
    candidate = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="avoid bypassing lock",
        mechanism="race on checkout path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="h1",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py"},
        status="dismissed",
        created_at=datetime.now(timezone.utc),
    )

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def get(self, cid, *, tenant_id=None):
            return candidate

    class FakeConstraintRepo:
        def __init__(self, conn):
            self.conn = conn

        def add_with_status(self, **kwargs):
            raise AssertionError("should not create a constraint")

    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeRepo)
    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintRepository", FakeConstraintRepo)

    result = review_constraint_candidate(
        conn,
        candidate_id=str(candidate.id),
        resolution="promoted",
        tenant_id="tenant-x",
    )

    assert result == {
        "status": "not_found",
        "candidate_id": str(candidate.id),
        "reviewed": False,
        "resolution": "promoted",
        "promoted_constraint_id": None,
        "created_constraint": False,
        "promotion_readiness": "hold",
    }
    conn.commit.assert_not_called()
    conn.rollback.assert_not_called()


# ── V5: a wire bundle must match the brief's persisted bundle ────────────────

def test_submit_hypotheses_rejects_a_bundle_that_differs_from_the_persisted_one(monkeypatch):
    import pytest
    from chips.mcp.tools import hypotheses as tool

    wire = _bundle_wire()
    persisted = tool._evidence_bundle_from_wire({**wire, "evidence": []})

    class FakeBundles:
        def __init__(self, conn):
            pass

        def get_for_brief(self, brief_id, *, tenant_id=None):
            assert tenant_id == "tenant-x"
            return persisted

    replaced: list = []
    monkeypatch.setattr(tool, "BriefEvidenceBundleRepository", FakeBundles)
    monkeypatch.setattr(
        tool, "BriefHypothesisRepository",
        lambda conn: MagicMock(replace_for_brief=lambda **kw: replaced.append(kw)),
    )
    with pytest.raises(ValueError, match="does not match the brief's persisted evidence bundle"):
        submit_hypotheses(
            evidence_bundle=wire, hypotheses=[_hypothesis("h1")], tenant_id="tenant-x",
            conn=MagicMock(),
        )
    assert replaced == []


def test_submit_hypotheses_accepts_the_persisted_bundle(monkeypatch):
    from chips.mcp.tools import hypotheses as tool

    wire = _bundle_wire()
    persisted = tool._evidence_bundle_from_wire(wire)

    class FakeBundles:
        def __init__(self, conn):
            pass

        def get_for_brief(self, brief_id, *, tenant_id=None):
            return persisted

    replaced: list = []
    monkeypatch.setattr(tool, "BriefEvidenceBundleRepository", FakeBundles)
    monkeypatch.setattr(
        tool, "BriefHypothesisRepository",
        lambda conn: MagicMock(replace_for_brief=lambda **kw: replaced.append(kw)),
    )
    monkeypatch.setattr(tool, "ConstraintCandidateRepository", lambda conn: MagicMock())
    submit_hypotheses(
        evidence_bundle=wire, hypotheses=[_hypothesis("h1")], tenant_id="tenant-x",
        conn=MagicMock(),
    )
    assert len(replaced) == 1
