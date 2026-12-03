from __future__ import annotations

import psycopg
from psycopg import sql


def get_diffs_for_scope(
    conn: psycopg.Connection,
    scope: str | None = None,
    limit: int = 10,
    tenant_id: str | None = None,
) -> dict:
    from chips.tenant import apply_tenant_clause

    commit_conditions: list[sql.Composable] = []
    commit_params: list = []

    if scope:
        commit_conditions.append(
            sql.SQL("EXISTS (SELECT 1 FROM unnest(files_changed) AS f WHERE f ILIKE %s)")
        )
        commit_params.append(f"%{scope}%")
    tenant_conditions: list[str] = []
    apply_tenant_clause(tenant_conditions, commit_params, tenant_id)
    if tenant_conditions:
        commit_conditions.append(sql.SQL("tenant_id = %s"))

    where_clause = (
        sql.SQL("WHERE {} ").format(
            sql.SQL(" AND ").join(commit_conditions)
        )
        if commit_conditions
        else sql.SQL("")
    )
    commit_params.append(limit)

    commit_query = sql.SQL(
        """
        SELECT sha, author, committed_at, message, files_changed
        FROM cortex_git_commits
        {}
        ORDER BY committed_at DESC
        LIMIT %s
        """
    ).format(where_clause)
    rows = conn.execute(commit_query, tuple(commit_params)).fetchall()

    commits = []
    for sha, author, committed_at, message, files_changed in rows:
        files = list(files_changed) if files_changed else []

        # Same rule as git.get_recent_commits (V6): cortex_cochange_pairs is a
        # global derived table with no tenant written, so a tenant read of it by
        # path could only show other tenants' counts. A tenant gets no pairs and
        # the table is not read, until pairs are tenant-scoped (P1).
        pairs: list = []
        if tenant_id is None:
            cochange_query = sql.SQL(
                """
                SELECT file_a, file_b, frequency
                FROM cortex_cochange_pairs
                WHERE {}
                ORDER BY frequency DESC
                LIMIT 10
                """
            ).format(sql.SQL("(file_a = ANY(%s) OR file_b = ANY(%s))"))
            pairs = conn.execute(cochange_query, (files, files)).fetchall()

        commits.append({
            "sha": sha,
            "author": author,
            "committed_at": committed_at.isoformat() if committed_at else None,
            "message": message,
            "files_changed": files,
            "cochange_pairs": [
                {"file_a": a, "file_b": b, "frequency": f}
                for a, b, f in pairs
            ],
            # R4: an empty list withheld from a tenant is not "no partners".
            "cochange_pairs_withheld": tenant_id is not None,
        })

    return {
        "scope": scope,
        "commits": commits,
        "status": "ok",
    }
