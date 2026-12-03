from __future__ import annotations
import psycopg
from psycopg import sql


def get_recent_commits(
    conn: psycopg.Connection, limit: int = 10, tenant_id: str | None = None
) -> list[dict]:
    # V6: tenant_id=None applies no filter (known limitation L1). A tenant gets
    # its own commits and NO co-change pairs: cortex_cochange_pairs is a global
    # derived table (no tenant written), so any read of it by path would show
    # other tenants' co-change counts. Empty until pairs are tenant-scoped.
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
        pairs = [] if tenant_id is not None else conn.execute(
            """
            SELECT file_a, file_b, frequency
            FROM cortex_cochange_pairs
            WHERE file_a = ANY(%s) OR file_b = ANY(%s)
            ORDER BY frequency DESC
            LIMIT 10
            """,
            (files_changed, files_changed),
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
            # R4: an empty list withheld from a tenant is not "no partners".
            "cochange_pairs_withheld": tenant_id is not None,
        })

    return result
