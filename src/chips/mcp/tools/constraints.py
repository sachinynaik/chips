from __future__ import annotations

import psycopg
from uuid import UUID

from chips.compiler.constraint_repository import ConstraintRepository
from chips.compiler.constraint_retire_suggestion_repository import (
    ConstraintRetireSuggestionRepository,
)
from chips.mcp.tools.review_queue import (
    classify_retire_readiness,
    prioritize_retire_suggestions,
    summarize_actionability,
    summarize_readiness,
    summarize_queue,
    summarize_triage,
    summarize_workflow_budget,
    utcnow as _utcnow,
)


def get_constraints(
    conn: psycopg.Connection,
    scope: str | None = None,
    tenant_id: str | None = None,
) -> dict:
    constraints = ConstraintRepository(conn).for_scope(scope, tenant_id=tenant_id)
    return {
        "status": "ok",
        "scope": scope,
        "tenant_id": tenant_id,
        "constraints": [
            {
                "id": str(c.id),
                "tenant_id": c.tenant_id,
                "scope_pattern": c.scope_pattern,
                "kind": c.kind,
                "text": c.text,
                "reason": c.reason,
                "source_kind": c.source_kind,
                "source_ref": c.source_ref,
                "target": c.target,
                "status": c.status,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in constraints
        ],
    }


def add_constraint(
    conn: psycopg.Connection,
    *,
    scope_pattern: str = "*",
    kind: str,
    text: str,
    reason: str | None = None,
    source_kind: str | None = None,
    source_ref: str | None = None,
    target: dict | None = None,
    tenant_id: str | None = None,
) -> dict:
    constraint_id = ConstraintRepository(conn).add(
        scope_pattern=scope_pattern,
        kind=kind,
        text=text,
        reason=reason,
        source_kind=source_kind,
        source_ref=source_ref,
        target=target,
        tenant_id=tenant_id,
    )
    return {
        "status": "ok",
        "constraint_id": str(constraint_id),
        "tenant_id": tenant_id,
        "scope_pattern": scope_pattern,
        "kind": kind,
        "text": text,
        "reason": reason,
        "source_kind": source_kind,
        "source_ref": source_ref,
        "target": target or {},
    }


def retire_constraint(
    conn: psycopg.Connection,
    constraint_id: str,
    tenant_id: str | None = None,
) -> dict:
    retired = ConstraintRepository(conn).retire(constraint_id, tenant_id=tenant_id)  # type: ignore[arg-type]
    return {
        "status": "ok",
        "constraint_id": constraint_id,
        "tenant_id": tenant_id,
        "retired": retired,
    }


def supersede_constraint(
    conn: psycopg.Connection,
    *,
    superseded_constraint_id: str,
    replacement_constraint_id: str,
    source_ref: str,
    tenant_id: str | None = None,
) -> dict:
    """Record an explicit human-approved replacement for an active constraint."""

    supersession_id = ConstraintRepository(conn).supersede(
        superseded_constraint_id=UUID(superseded_constraint_id),
        replacement_constraint_id=UUID(replacement_constraint_id),
        tenant_id=tenant_id,
        source_ref=source_ref,
    )
    return {
        "status": "ok",
        "supersession_id": str(supersession_id),
        "superseded_constraint_id": superseded_constraint_id,
        "replacement_constraint_id": replacement_constraint_id,
        "tenant_id": tenant_id,
    }


def get_retire_suggestions(
    conn: psycopg.Connection,
    *,
    status: str = "pending",
    tenant_id: str | None = None,
    verifier_status: str | None = None,
) -> dict:
    suggestions = prioritize_retire_suggestions(
        ConstraintRetireSuggestionRepository(conn).list(
            status=status,
            tenant_id=tenant_id,
            verifier_status=verifier_status,
        )
    )
    readiness_summary = summarize_readiness(
        suggestions,
        classifier=classify_retire_readiness,
    )
    queue_summary = summarize_queue(suggestions, now=_utcnow())
    actionability_summary = summarize_actionability(readiness_summary)
    return {
        "status": "ok",
        "suggestions": [
            {
                "suggestion_id": str(s.id),
                "tenant_id": s.tenant_id,
                "constraint_id": str(s.constraint_id),
                "source_brief_outcome_id": str(s.source_brief_outcome_id),
                "source_brief_id": str(s.source_brief_id),
                "accepted_hypothesis_id": (
                    str(s.accepted_hypothesis_id) if s.accepted_hypothesis_id else None
                ),
                "status": s.status,
                "created_at": s.created_at.isoformat() if s.created_at else None,
                "reviewed_at": s.reviewed_at.isoformat() if s.reviewed_at else None,
                "constraint_kind": s.constraint_kind,
                "constraint_text": s.constraint_text,
                "constraint_target": s.constraint_target,
                "source_verifier_outcome": s.source_verifier_outcome,
                "retire_readiness": classify_retire_readiness(s),
            }
            for s in suggestions
        ],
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


def review_retire_suggestion(
    conn: psycopg.Connection,
    *,
    suggestion_id: str,
    resolution: str,
    tenant_id: str | None = None,
) -> dict:
    repo = ConstraintRetireSuggestionRepository(conn)
    suggestion = repo.get(UUID(suggestion_id), tenant_id=tenant_id)
    if suggestion is None:
        return {
            "status": "not_found",
            "suggestion_id": suggestion_id,
            "reviewed": False,
            "resolution": resolution,
            "retire_readiness": None,
        }
    retire_readiness = classify_retire_readiness(suggestion)
    if resolution == "retired" and retire_readiness != "ready":
        return {
            "status": "blocked",
            "suggestion_id": suggestion_id,
            "reviewed": False,
            "resolution": resolution,
            "retire_readiness": retire_readiness,
            "reason": "retire_not_ready",
        }
    reviewed = repo.review(
        UUID(suggestion_id),
        resolution=resolution,
        tenant_id=tenant_id,
    )
    return {
        "status": "ok" if reviewed else "not_found",
        "suggestion_id": suggestion_id,
        "reviewed": reviewed,
        "resolution": resolution,
        "retire_readiness": retire_readiness,
    }
