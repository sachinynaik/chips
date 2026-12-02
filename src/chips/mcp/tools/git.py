from __future__ import annotations
import psycopg
from psycopg import sql


def get_recent_commits(
    conn: psycopg.Connection, limit: int = 10, tenant_id: str | None = None
) -> list[dict]:
    # V6: tenant_id=None applies no filter (known limitation L1); a tenant
    # filters both the commits and their co-change pairs.
    tenant_clause = sql.SQL("WHERE tenant_id = %s ") if tenant_id is not None else sql.SQL("")
    tenant_params: tuple = (tenant_id,) if tenant_id is not None else ()
    commits = conn.execute(
        sql.SQL(
            """
        SELECT sha, author, committed_at, message, files_changed
        FROM cortex_git_commits
        {}ORDER BY committed_at DESC
        LIMIT %s
        """
        ).format(tenant_clause),
        (*tenant_params, limit),
    ).fetchall()

    result = []
    for sha, author, committed_at, message, files_changed in commits:
        pair_tenant = sql.SQL(" AND tenant_id = %s") if tenant_id is not None else sql.SQL("")
        pairs = conn.execute(
            sql.SQL(
                """
            SELECT file_a, file_b, frequency
            FROM cortex_cochange_pairs
            WHERE (file_a = ANY(%s) OR file_b = ANY(%s)){}
            ORDER BY frequency DESC
            LIMIT 10
            """
            ).format(pair_tenant),
            (files_changed, files_changed, *tenant_params),
        ).fetchall()

        result.append({
            "sha": sha,
            "author": author,
            "committed_at": committed_at.isoformat() if committed_at else None,
            "message": message,
            "files_changed": list(files_changed) if files_changed else [],
            "cochange_pairs": [
                {"file_a": a, "file_b": b, "frequency": f}
                for a, b, f in pairs
            ],
        })

    return result
