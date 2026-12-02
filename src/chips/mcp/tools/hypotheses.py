from __future__ import annotations

from typing import Any, cast
from uuid import UUID

import psycopg

from chips.compiler.brief_evidence_bundle_repository import BriefEvidenceBundleRepository
from chips.compiler.brief_hypothesis_repository import BriefHypothesisRepository
from chips.compiler.constraint_candidate_repository import ConstraintCandidateRepository
from chips.compiler.constraint_repository import ConstraintRepository
from chips.compiler.evidence_bundle_persistence import evidence_bundle_to_payload
from chips.compiler.hypothesis import rank_hypotheses
from chips.compiler.models import ConstraintCandidate, EvidenceBundle, EvidenceItem, Hypothesis
from chips.mcp.tools.review_queue import (
    classify_candidate_promotion_readiness,
    prioritize_constraint_candidates,
    summarize_actionability,
    summarize_readiness,
    summarize_queue,
    summarize_triage,
    summarize_workflow_budget,
    utcnow as _utcnow,
)


def _evidence_item_from_wire(payload: dict) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=payload["evidence_id"],
        kind=payload["kind"],
        label=payload["label"],
        text=payload["text"],
        weight=payload.get("weight", 0.0),
        constraint_kind=payload.get("constraint_kind"),
        target=payload.get("target") or {},
        refs=payload.get("refs") or {},
    )


def _evidence_bundle_from_wire(payload: dict) -> EvidenceBundle:
    from uuid import UUID

    return EvidenceBundle(
        bundle_id=UUID(payload["bundle_id"]),
        constraints=[_evidence_item_from_wire(item) for item in payload.get("constraints", [])],
        evidence=[_evidence_item_from_wire(item) for item in payload.get("evidence", [])],
    )


def _hypothesis_from_wire(payload: dict) -> Hypothesis:
    return Hypothesis(
        hypothesis_id=payload["hypothesis_id"],
        claim=payload["claim"],
        mechanism=payload["mechanism"],
        cited_evidence=list(payload.get("cited_evidence", [])),
        touched_paths=list(payload.get("touched_paths", [])),
        touched_symbols=list(payload.get("touched_symbols", [])),
        declared_violations=list(payload.get("declared_violations", [])),
        predicted_checks=list(payload.get("predicted_checks", [])),
        rank_hint=payload.get("rank_hint"),
    )


def _proposed_target(hypothesis: Hypothesis) -> dict:
    target: dict[str, str] = {}
    paths = sorted(set(hypothesis.touched_paths))
    symbols = sorted(set(hypothesis.touched_symbols))
    if len(paths) == 1:
        target["path"] = paths[0]
    if len(symbols) == 1:
        target["symbol"] = symbols[0]
    return target


def _constraint_candidate_to_wire(candidate: ConstraintCandidate) -> dict:
    return {
        "claim": candidate.claim,
        "mechanism": candidate.mechanism,
        "cited_evidence": candidate.cited_evidence,
        "source_brief_id": str(candidate.source_brief_id),
        "source_hypothesis_id": candidate.source_hypothesis_id,
        "tenant_id": candidate.tenant_id,
        "scope": candidate.scope,
        "proposed_kind": candidate.proposed_kind,
        "proposed_target": candidate.proposed_target,
    }


def _queued_candidate_to_wire(candidate) -> dict:
    return {
        "candidate_id": str(candidate.id),
        "tenant_id": candidate.tenant_id,
        "scope": candidate.scope,
        "claim": candidate.claim,
        "mechanism": candidate.mechanism,
        "cited_evidence": candidate.cited_evidence,
        "source_brief_id": str(candidate.source_brief_id),
        "source_hypothesis_id": candidate.source_hypothesis_id,
        "proposed_kind": candidate.proposed_kind,
        "proposed_target": candidate.proposed_target,
        "status": candidate.status,
        "promoted_constraint_id": str(candidate.promoted_constraint_id) if candidate.promoted_constraint_id else None,
        "created_at": candidate.created_at.isoformat() if candidate.created_at else None,
        "reviewed_at": candidate.reviewed_at.isoformat() if candidate.reviewed_at else None,
        "source_verifier_outcome": candidate.source_verifier_outcome,
        "promotion_readiness": classify_candidate_promotion_readiness(candidate),
    }


def submit_hypotheses(
    *,
    evidence_bundle: dict,
    hypotheses: list[dict],
    rejected_hypothesis_ids: list[str] | None = None,
    scope: str | None = None,
    tenant_id: str | None = None,
    conn: psycopg.Connection | None = None,
) -> dict:
    bundle = _evidence_bundle_from_wire(evidence_bundle)
    hypothesis_models = [_hypothesis_from_wire(item) for item in hypotheses]
    ranked = rank_hypotheses(hypothesis_models, bundle)

    by_id = {h.hypothesis_id: h for h in hypothesis_models}
    rejected = rejected_hypothesis_ids or []
    unknown_rejected = [hid for hid in rejected if hid not in by_id]
    candidates = [
        ConstraintCandidate(
            claim=by_id[hid].claim,
            mechanism=by_id[hid].mechanism,
            cited_evidence=by_id[hid].cited_evidence,
            source_brief_id=bundle.bundle_id,
            source_hypothesis_id=hid,
            tenant_id=tenant_id,
            scope=scope,
            proposed_target=_proposed_target(by_id[hid]),
        )
        for hid in rejected
        if hid in by_id
    ]

    ranked_wire = []
    for score in ranked:
        source = by_id[score.hypothesis_id]
        ranked_wire.append(
            {
                "hypothesis_id": score.hypothesis_id,
                "claim": source.claim,
                "mechanism": source.mechanism,
                "cited_evidence": source.cited_evidence,
                "touched_paths": source.touched_paths,
                "touched_symbols": source.touched_symbols,
                "declared_violations": source.declared_violations,
                "predicted_checks": source.predicted_checks,
                "rank_hint": source.rank_hint,
                "score": score.score,
                "coverage": score.coverage,
                "contradiction": score.contradiction,
                "corroboration": score.corroboration,
                "proximity": score.proximity,
                "unique_kinds": score.unique_kinds,
                "violations": [
                    {"kind": violation.kind, "detail": violation.detail}
                    for violation in score.violations
                ],
            }
        )

    queue_repo = ConstraintCandidateRepository(conn) if conn is not None else None
    if conn is not None:
        # V5: rank and persist only against the brief's own evidence. A brief
        # without a persisted bundle (legacy) is still tenant-checked on write.
        persisted = BriefEvidenceBundleRepository(conn).get_for_brief(
            bundle.bundle_id, tenant_id=tenant_id
        )
        if persisted is not None and evidence_bundle_to_payload(persisted) != evidence_bundle_to_payload(bundle):
            raise ValueError("evidence bundle does not match the brief's persisted evidence bundle")
        BriefHypothesisRepository(conn).replace_for_brief(
            brief_id=bundle.bundle_id,
            tenant_id=tenant_id,
            ranked_hypotheses=ranked_wire,
        )
    candidate_rows = []
    for candidate in candidates:
        payload = _constraint_candidate_to_wire(candidate)
        if queue_repo is not None:
            payload["candidate_id"] = str(queue_repo.enqueue(candidate))
        candidate_rows.append(payload)

    return {
        "bundle_id": str(bundle.bundle_id),
        "ranked_hypotheses": ranked_wire,
        "constraint_candidates": candidate_rows,
        "unknown_rejected_hypothesis_ids": unknown_rejected,
    }


def get_constraint_candidates(
    conn: psycopg.Connection,
    *,
    scope: str | None = None,
    status: str = "pending",
    tenant_id: str | None = None,
    verifier_status: str | None = None,
) -> dict:
    candidates = prioritize_constraint_candidates(
        ConstraintCandidateRepository(conn).list(
        scope=scope,
        status=status,
        tenant_id=tenant_id,
        verifier_status=verifier_status,
        )
    )
    readiness_summary = summarize_readiness(
        candidates,
        classifier=classify_candidate_promotion_readiness,
    )
    queue_summary = summarize_queue(candidates, now=_utcnow())
    actionability_summary = summarize_actionability(readiness_summary)
    return {
        "status": "ok",
        "candidates": [_queued_candidate_to_wire(candidate) for candidate in candidates],
        "queue_summary": queue_summary,
        "readiness_summary": readiness_summary,
        "actionability_summary": actionability_summary,
        "workflow_budget_summary": summarize_workflow_budget(
            queue_summary=queue_summary,
            actionability_summary=actionability_summary,
        ),
        "triage_summary": summarize_triage(
            queue_summary=queue_summary,
            actionability_summary=actionability_summary,
        ),
    }


def review_constraint_candidate(
    conn: psycopg.Connection,
    *,
    candidate_id: str,
    resolution: str,
    promoted_constraint_id: str | None = None,
    tenant_id: str | None = None,
) -> dict:
    candidate_repo = ConstraintCandidateRepository(conn)
    candidate_repo_api = cast(Any, candidate_repo)
    promoted_constraint_uuid = UUID(promoted_constraint_id) if promoted_constraint_id else None
    created_constraint = False
    try:
        candidate = candidate_repo_api.get(UUID(candidate_id), tenant_id=tenant_id)
        promotion_readiness = (
            classify_candidate_promotion_readiness(candidate)
            if candidate is not None
            else None
        )
        # Advisory only (owner ruling 2026-11-30): promotion_readiness comes
        # from the shadow durability verifier and never blocks the reviewer.
        if resolution == "promoted" and promoted_constraint_uuid is not None:
            if candidate is None or candidate.status != "pending":
                reviewed = False
            else:
                linked_constraint = ConstraintRepository(conn).get_active(
                    promoted_constraint_uuid, tenant_id=tenant_id, for_update=True
                )
                if linked_constraint is None:
                    raise ValueError(
                        "promoted_constraint_id must reference an active constraint "
                        "in the candidate tenant"
                    )
                reviewed = candidate_repo_api.review(
                    UUID(candidate_id),
                    resolution=resolution,
                    promoted_constraint_id=promoted_constraint_uuid,
                    tenant_id=tenant_id,
                    commit=False,
                )
                if reviewed:
                    conn.commit()
                else:
                    conn.rollback()
        elif resolution == "promoted" and promoted_constraint_uuid is None:
            if candidate is None or candidate.status != "pending":
                reviewed = False
            else:
                # V10: never widen an unscoped candidate to a global ("*") constraint.
                # The reviewer adds the constraint with an explicit scope_pattern and
                # links it through promoted_constraint_id instead.
                if candidate.scope is None or not candidate.scope.strip():
                    raise ValueError(
                        "an unscoped candidate cannot be auto-promoted; add the constraint "
                        "with an explicit scope_pattern and pass promoted_constraint_id"
                    )
                promoted_constraint_uuid, created_constraint = ConstraintRepository(conn).add_with_status(
                    scope_pattern=candidate.scope,
                    kind=candidate.proposed_kind,
                    text=candidate.claim,
                    reason=candidate.mechanism,
                    source_kind="constraint_candidate",
                    source_ref=f"candidate:{candidate.id}",
                    target=candidate.proposed_target,
                    tenant_id=candidate.tenant_id,
                    commit=False,
                )
                reviewed = candidate_repo_api.review(
                    UUID(candidate_id),
                    resolution=resolution,
                    promoted_constraint_id=promoted_constraint_uuid,
                    tenant_id=tenant_id,
                    commit=False,
                )
                if reviewed:
                    conn.commit()
                else:
                    conn.rollback()
        else:
            reviewed = candidate_repo_api.review(
                UUID(candidate_id),
                resolution=resolution,
                promoted_constraint_id=promoted_constraint_uuid,
                tenant_id=tenant_id,
            )
    except Exception:
        conn.rollback()
        raise
    return {
        "status": "ok" if reviewed else "not_found",
        "candidate_id": candidate_id,
        "reviewed": reviewed,
        "resolution": resolution,
        "promoted_constraint_id": str(promoted_constraint_uuid) if promoted_constraint_uuid else None,
        "created_constraint": created_constraint,
        "promotion_readiness": promotion_readiness,
    }
