from __future__ import annotations

import psycopg
from psycopg import sql

_VALID_OUTCOMES = ("success", "partial", "failure", "abandoned")


def _tenant_clause(tenant_id: str | None) -> tuple[sql.SQL, tuple[str, ...]]:
    """Strict isolation: a tenant sees only its briefs; no tenant sees only untenanted ones."""
    if tenant_id is None:
        return sql.SQL("AND tenant_id IS NULL"), ()
    return sql.SQL("AND tenant_id = %s"), (tenant_id,)


def get_brief(conn: psycopg.Connection, brief_id: str, tenant_id: str | None = None) -> dict:
    clause, tenant_params = _tenant_clause(tenant_id)
    row = conn.execute(
        sql.SQL("""
        SELECT brief_id, task, scope, generated_at, latency_ms,
               compressed_context, post_task_outcome, outcome_recorded_at,
               agent_edited_files
        FROM cortex_briefs
        WHERE brief_id = %s {clause}
        """).format(clause=clause),
        (brief_id, *tenant_params),
    ).fetchone()
    if row is None:
        return {"status": "not_found", "brief_id": brief_id}
    return {
        "status": "ok",
        "brief_id": str(row[0]),
        "task": row[1],
        "scope": row[2],
        "generated_at": str(row[3]) if row[3] else None,
        "latency_ms": row[4],
        "compressed_context": row[5],
        "post_task_outcome": row[6],
        "outcome_recorded_at": str(row[7]) if row[7] else None,
        "agent_edited_files": list(row[8] or []),
    }


def record_outcome(
    conn: psycopg.Connection,
    brief_id: str,
    outcome: str,
    notes: str | None = None,
    edited_files: list[str] | None = None,
    tenant_id: str | None = None,
) -> dict:
    if outcome not in _VALID_OUTCOMES:
        return {
            "status": "error",
            "message": f"Invalid outcome {outcome!r}. Must be one of: {_VALID_OUTCOMES}",
        }
    clause, tenant_params = _tenant_clause(tenant_id)
    if edited_files:
        # Merge, never replace: agent_edited_files is the durability verifier's input
        # and other outcome writers add to it concurrently.
        result = conn.execute(
            sql.SQL("""
            UPDATE cortex_briefs
            SET post_task_outcome    = %s,
                agent_edited_files   = ARRAY(
                    SELECT DISTINCT unnest(COALESCE(agent_edited_files, '{{}}'::text[]) || %s::text[])
                    ORDER BY 1
                ),
                outcome_recorded_at  = now(),
                soft_context         = COALESCE(soft_context || E'\\n' || %s, %s)
            WHERE brief_id = %s {clause}
            """).format(clause=clause),
            (outcome, edited_files, notes, notes, brief_id, *tenant_params),
        )
    else:
        result = conn.execute(
            sql.SQL("""
            UPDATE cortex_briefs
            SET post_task_outcome    = %s,
                outcome_recorded_at  = now(),
                soft_context         = COALESCE(soft_context || E'\\n' || %s, %s)
            WHERE brief_id = %s {clause}
            """).format(clause=clause),
            (outcome, notes, notes, brief_id, *tenant_params),
        )
    if result.rowcount == 0:
        return {"status": "not_found", "brief_id": brief_id}
    conn.commit()
    return {"status": "ok", "brief_id": brief_id, "outcome": outcome}
