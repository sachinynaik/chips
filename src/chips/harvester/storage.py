from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import LiteralString, Protocol, cast, runtime_checkable

import psycopg
from psycopg import sql

from chips.harvester.defect_corpus import extract_defect_evidence
from chips.harvester.defect_corpus import high_precision_defect_sql
from chips.harvester.git_reader import CommitRecord
from chips.harvester.repository_scope import RepositoryScope
from chips.tenant import build_tenant_scope


TRUTH_TABLES = ("cortex_git_commits",)
DERIVED_TABLES = (
    "cortex_defect_corpus",
    "cortex_cochange_pairs",
    "cortex_file_signals",
    "cortex_file_signal_snapshots",
)


@dataclass(frozen=True)
class IngestedCommitCursor:
    sha: str
    committed_at: datetime


class RepositoryScopeCollisionError(RuntimeError):
    """Raised when a global legacy SHA belongs to a different repository scope."""


class LegacyUnscopedHistoryError(RepositoryScopeCollisionError):
    """Raised when a scoped harvest meets a SHA stored before repository scoping (H5).

    The row has no repository_id, so it is not another repository's commit: the
    database holds unscoped history, and the operator must pick one mode for it.
    """


def is_truth_table(table_name: str) -> bool:
    return table_name in TRUTH_TABLES


def is_derived_table(table_name: str) -> bool:
    return table_name in DERIVED_TABLES


@runtime_checkable
class HarvesterReadStore(Protocol):
    """Read capability required by compiler retrieval."""

    def file_signals_for_paths(
        self,
        files: list[str],
        tenant_id: str | None = None,
    ) -> list[
        tuple[str, float | None, float | None, str | None, int | None, int | None, datetime | None]
    ]: ...

    def files_for_commit_sources(self, sources: list[str]) -> Mapping[str, list[str]]: ...

    def cochanges_for_files(
        self,
        files: list[str],
        limit: int = 10,
        tenant_id: str | None = None,
    ) -> list[tuple[str, str, int, datetime | None]]: ...

    def test_cochanges_for_files(
        self,
        files: list[str],
        limit: int = 10,
        tenant_id: str | None = None,
    ) -> list[tuple[str, str, int, datetime | None]]: ...


@runtime_checkable
class HarvesterTestContextStore(Protocol):
    """Read capability required by the test-context MCP tool."""

    def test_file_signals(
        self,
        scope: str | None = None,
        limit: int = 20,
        tenant_id: str | None = None,
    ) -> list[tuple[str, float | None, float | None, str | None, int | None, int | None]]: ...

    def test_cochanges(
        self,
        scope: str | None = None,
        limit: int = 10,
        tenant_id: str | None = None,
    ) -> list[tuple[str, str, int]]: ...


@runtime_checkable
class HarvesterStore(HarvesterReadStore, HarvesterTestContextStore, Protocol):
    # Returns only the commits this call inserted (already-present SHAs are skipped).
    def append_git_commits(self, commits: list[CommitRecord]) -> list[CommitRecord]: ...

    def truth_commits(self) -> list[CommitRecord]: ...

    def clear_derived_tables(self) -> None: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def rebuild_defect_corpus(self, commits: list[CommitRecord]) -> None: ...

    def rebuild_defect_corpus_for_shas(self, shas: list[str]) -> None: ...

    def merge_cochange_pairs(self, pairs: list[tuple[str, str, int]]) -> None: ...

    def partner_frequencies(self, file_path: str) -> Mapping[str, float]: ...

    def upsert_file_signal(
        self,
        *,
        file_path: str,
        churn_score: float,
        cochange_entropy: float,
        generated_kind: str | None,
    ) -> None: ...

    def snapshot_file_signal(
        self,
        *,
        basis_sha: str,
        file_path: str,
        churn_score: float,
        cochange_entropy: float,
        generated_kind: str | None,
        fragility: float,
        fragility_complete: bool,
        fragility_inputs_present: list[str],
        fragility_inputs_missing: list[str],
    ) -> None: ...

    def latest_ingested_sha(self) -> str | None: ...

    def ingested_shas_among(self, shas: list[str]) -> set[str]: ...

    def latest_ingested_commit_cursor(self) -> "IngestedCommitCursor | None": ...

class PostgresHarvesterStore:
    def __init__(
        self,
        conn: psycopg.Connection,
        *,
        repository_scope: RepositoryScope | None = None,
    ) -> None:
        self._conn = conn
        self._repository_scope = repository_scope

    def _raw_git_scope_predicate(self) -> tuple[sql.SQL | None, tuple[object, ...]]:
        """Return the configured raw-Git ownership predicate, if any."""
        if self._repository_scope is None:
            return None, ()
        if self._repository_scope.tenant_id is None:
            return sql.SQL("repository_id = %s AND tenant_id IS NULL"), (
                str(self._repository_scope.repository_id),
            )
        return sql.SQL("repository_id = %s AND tenant_id = %s"), (
            str(self._repository_scope.repository_id),
            self._repository_scope.tenant_id,
        )

    def append_git_commits(self, commits: list[CommitRecord]) -> list[CommitRecord]:
        inserted: list[CommitRecord] = []
        for commit in commits:
            if self._repository_scope is None:
                cursor = self._conn.execute(
                    """
                    INSERT INTO cortex_git_commits
                        (sha, author, committed_at, message, files_changed)
                    VALUES (%s, %s, %s::timestamptz, %s, %s)
                    ON CONFLICT (sha) DO NOTHING
                    RETURNING sha
                    """,
                    (
                        commit.sha,
                        commit.author,
                        commit.committed_at,
                        commit.message,
                        commit.files_changed,
                    ),
                )
                if cursor.fetchone() is not None:
                    inserted.append(commit)
                continue

            # The no-op DO UPDATE returns the row for a same-scope duplicate, so
            # the scope check still sees it. xmax = 0 holds only for a row this
            # statement inserted; an updated (already present) row carries our xid.
            cursor = self._conn.execute(
                """
                INSERT INTO cortex_git_commits
                    (sha, repository_id, tenant_id, author, committed_at, message, files_changed)
                VALUES (%s, %s, %s, %s, %s::timestamptz, %s, %s)
                ON CONFLICT (sha) DO UPDATE SET sha = EXCLUDED.sha
                WHERE cortex_git_commits.repository_id = EXCLUDED.repository_id
                  AND cortex_git_commits.tenant_id IS NOT DISTINCT FROM EXCLUDED.tenant_id
                RETURNING sha, (xmax = 0) AS inserted
                """,
                (
                    commit.sha,
                    str(self._repository_scope.repository_id),
                    self._repository_scope.tenant_id,
                    commit.author,
                    commit.committed_at,
                    commit.message,
                    commit.files_changed,
                ),
            )
            row = cursor.fetchone()
            if row is None:
                owner = self._conn.execute(
                    "SELECT repository_id FROM cortex_git_commits WHERE sha = %s",
                    (commit.sha,),
                ).fetchone()
                if owner is not None and owner[0] is None:
                    raise LegacyUnscopedHistoryError(
                        f"raw Git commit {commit.sha} predates repository scoping (it has "
                        "no repository_id): this database holds unscoped history. Harvest "
                        "this repository into a fresh database, or unset "
                        "CHIPS_REPOSITORY_ID and CHIPS_TENANT_ID to keep harvesting it unscoped"
                    )
                raise RepositoryScopeCollisionError(
                    "raw Git commit SHA belongs to a different repository scope"
                )
            if row[1] is True:
                inserted.append(commit)
        return inserted

    def truth_commits(self) -> list[CommitRecord]:
        predicate, params = self._raw_git_scope_predicate()
        statement = sql.SQL("""
            SELECT sha, author, committed_at, message, files_changed
            FROM cortex_git_commits
        """)
        if predicate is not None:
            statement += sql.SQL(" WHERE ") + predicate
        statement += sql.SQL(" ORDER BY committed_at ASC, sha ASC")
        rows = self._conn.execute(statement, params).fetchall()
        return [
            CommitRecord(
                sha=row[0],
                author=row[1],
                committed_at=row[2].isoformat() if hasattr(row[2], "isoformat") else row[2],
                message=row[3],
                files_changed=row[4],
            )
            for row in rows
        ]

    def clear_derived_tables(self) -> None:
        self._conn.execute("DELETE FROM cortex_defect_corpus")
        self._conn.execute("DELETE FROM cortex_cochange_pairs")
        self._conn.execute("DELETE FROM cortex_file_signals")
        self._conn.execute("DELETE FROM cortex_file_signal_snapshots")

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def rebuild_defect_corpus(self, commits: list[CommitRecord]) -> None:
        for commit in commits:
            evidence = extract_defect_evidence(commit.message)
            self._conn.execute(
                """
                INSERT INTO cortex_defect_corpus (
                    sha,
                    issue_refs,
                    revert_of_sha,
                    has_bug_keyword,
                    has_defect_keyword,
                    has_hotfix_keyword,
                    has_incident_keyword,
                    captured_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (sha)
                DO UPDATE SET
                    issue_refs = EXCLUDED.issue_refs,
                    revert_of_sha = EXCLUDED.revert_of_sha,
                    has_bug_keyword = EXCLUDED.has_bug_keyword,
                    has_defect_keyword = EXCLUDED.has_defect_keyword,
                    has_hotfix_keyword = EXCLUDED.has_hotfix_keyword,
                    has_incident_keyword = EXCLUDED.has_incident_keyword,
                    captured_at = now()
                """,
                (
                    commit.sha,
                    evidence.issue_refs,
                    evidence.revert_of_sha,
                    evidence.has_bug_keyword,
                    evidence.has_defect_keyword,
                    evidence.has_hotfix_keyword,
                    evidence.has_incident_keyword,
                ),
            )

    def rebuild_defect_corpus_for_shas(self, shas: list[str]) -> None:
        if not shas:
            return
        predicate, scope_params = self._raw_git_scope_predicate()
        if predicate is None:
            rows = self._conn.execute(
                """
                SELECT sha, author, committed_at, message, files_changed
                FROM cortex_git_commits
                WHERE sha = ANY(%s)
                ORDER BY committed_at ASC, sha ASC
                """,
                (shas,),
            ).fetchall()
        else:
            statement = (
                sql.SQL(
                    """
                    SELECT sha, author, committed_at, message, files_changed
                    FROM cortex_git_commits
                    WHERE sha = ANY(%s) AND
                    """
                )
                + predicate
                + sql.SQL(" ORDER BY committed_at ASC, sha ASC")
            )
            rows = self._conn.execute(statement, (shas, *scope_params)).fetchall()
        commits = [
            CommitRecord(
                sha=row[0],
                author=row[1],
                committed_at=row[2].isoformat() if hasattr(row[2], "isoformat") else row[2],
                message=row[3],
                files_changed=row[4],
            )
            for row in rows
        ]
        self.rebuild_defect_corpus(commits)

    def merge_cochange_pairs(self, pairs: list[tuple[str, str, int]]) -> None:
        for file_a, file_b, freq in pairs:
            self._conn.execute(
                """
                INSERT INTO cortex_cochange_pairs (file_a, file_b, frequency, last_seen_at)
                VALUES (%s, %s, %s, now())
                ON CONFLICT (file_a, file_b)
                DO UPDATE SET
                    frequency = cortex_cochange_pairs.frequency + EXCLUDED.frequency,
                    last_seen_at = now()
                """,
                (file_a, file_b, freq),
            )

    def partner_frequencies(self, file_path: str) -> Mapping[str, float]:
        rows = self._conn.execute(
            """
            SELECT file_a, file_b, frequency
            FROM cortex_cochange_pairs
            WHERE file_a = %s OR file_b = %s
            """,
            (file_path, file_path),
        ).fetchall()
        partner_frequencies: dict[str, float] = {}
        for file_a, file_b, frequency in rows:
            partner = file_b if file_a == file_path else file_a
            partner_frequencies[partner] = float(frequency)
        return partner_frequencies

    def upsert_file_signal(
        self,
        *,
        file_path: str,
        churn_score: float,
        cochange_entropy: float,
        generated_kind: str | None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO cortex_file_signals
                (file_path, churn_score, cochange_entropy, generated_kind, last_changed_at, updated_at)
            VALUES (%s, %s, %s, %s, now(), now())
            ON CONFLICT (file_path)
            DO UPDATE SET
                churn_score = cortex_file_signals.churn_score + EXCLUDED.churn_score,
                cochange_entropy = EXCLUDED.cochange_entropy,
                generated_kind = EXCLUDED.generated_kind,
                last_changed_at = now(),
                updated_at = now()
            """,
            (file_path, churn_score, cochange_entropy, generated_kind),
        )

    def snapshot_file_signal(
        self,
        *,
        basis_sha: str,
        file_path: str,
        churn_score: float,
        cochange_entropy: float,
        generated_kind: str | None,
        fragility: float,
        fragility_complete: bool,
        fragility_inputs_present: list[str],
        fragility_inputs_missing: list[str],
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO cortex_file_signal_snapshots (
                basis_sha,
                file_path,
                churn_score,
                cochange_entropy,
                generated_kind,
                fragility,
                fragility_complete,
                fragility_inputs_present,
                fragility_inputs_missing,
                captured_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, now())
            """,
            (
                basis_sha,
                file_path,
                churn_score,
                cochange_entropy,
                generated_kind,
                fragility,
                fragility_complete,
                fragility_inputs_present,
                fragility_inputs_missing,
            ),
        )

    def latest_ingested_sha(self) -> str | None:
        predicate, params = self._raw_git_scope_predicate()
        if predicate is None:
            row = self._conn.execute(
                """
                SELECT sha FROM cortex_git_commits
                ORDER BY committed_at DESC
                LIMIT 1
                """
            ).fetchone()
            return row[0] if row else None
        statement = sql.SQL("SELECT sha FROM cortex_git_commits")
        statement += sql.SQL(" WHERE ") + predicate
        statement += sql.SQL(" ORDER BY committed_at DESC LIMIT 1")
        row = self._conn.execute(statement, params).fetchone()
        return row[0] if row else None

    def ingested_shas_among(self, shas: list[str]) -> set[str]:
        """Which of ``shas`` are already in truth, in this store's scope (R10)."""
        if not shas:
            return set()
        predicate, params = self._raw_git_scope_predicate()
        if predicate is None:
            rows = self._conn.execute(
                "SELECT sha FROM cortex_git_commits WHERE sha = ANY(%s)", (shas,)
            ).fetchall()
        else:
            statement = sql.SQL("SELECT sha FROM cortex_git_commits WHERE sha = ANY(%s) AND ") + predicate
            rows = self._conn.execute(statement, (shas, *params)).fetchall()
        return {row[0] for row in rows}

    def latest_ingested_commit_cursor(self) -> "IngestedCommitCursor | None":
        predicate, params = self._raw_git_scope_predicate()
        if predicate is None:
            row = self._conn.execute(
                """
                SELECT sha, committed_at
                FROM cortex_git_commits
                ORDER BY committed_at DESC
                LIMIT 1
                """
            ).fetchone()
            if row is None:
                return None
            return IngestedCommitCursor(sha=row[0], committed_at=row[1])
        statement = sql.SQL("SELECT sha, committed_at FROM cortex_git_commits")
        statement += sql.SQL(" WHERE ") + predicate
        statement += sql.SQL(" ORDER BY committed_at DESC LIMIT 1")
        row = self._conn.execute(statement, params).fetchone()
        if row is None:
            return None
        return IngestedCommitCursor(sha=row[0], committed_at=row[1])

    def file_signals_for_paths(
        self,
        files: list[str],
        tenant_id: str | None = None,
    ) -> list[
        tuple[str, float | None, float | None, str | None, int | None, int | None, datetime | None]
    ]:
        scoped = build_tenant_scope(["file_path = ANY(%s)"], [files], tenant_id)
        predicate = high_precision_defect_sql("d")
        query = sql.SQL(
            """
            SELECT
                file_path,
                churn_score,
                cochange_entropy,
                generated_kind,
                (
                    SELECT COUNT(DISTINCT g.sha)
                    FROM cortex_git_commits g
                    JOIN cortex_defect_corpus d ON d.sha = g.sha
                    WHERE g.files_changed && ARRAY[cortex_file_signals.file_path]
                      AND {predicate}
                ) AS defect_history_count,
                failure_count,
                last_changed_at
            FROM cortex_file_signals
            WHERE {conditions}
            """,
        ).format(
            predicate=sql.SQL(cast(LiteralString, predicate)),
            conditions=sql.SQL(" AND ").join(
                sql.SQL(cast(LiteralString, condition)) for condition in scoped.conditions
            ),
        )
        return self._conn.execute(
            query,
            tuple(scoped.params),
        ).fetchall()

    def files_for_commit_sources(self, sources: list[str]) -> Mapping[str, list[str]]:
        if not sources:
            return {}
        predicate, scope_params = self._raw_git_scope_predicate()
        statement = sql.SQL("""
            SELECT sha, files_changed
            FROM cortex_git_commits
            WHERE sha = ANY(%s)
        """)
        if predicate is not None:
            statement += sql.SQL(" AND ") + predicate
        rows = self._conn.execute(
            statement,
            (sources, *scope_params),
        ).fetchall()
        return {str(sha): list(files_changed or []) for sha, files_changed in rows}

    def cochanges_for_files(
        self,
        files: list[str],
        limit: int = 10,
        tenant_id: str | None = None,
    ) -> list[tuple[str, str, int, datetime | None]]:
        if tenant_id is not None:
            return []  # pairs are global (no tenant written): a tenant gets none, unread (V6, P1)
        scoped = build_tenant_scope(
            ["(file_a = ANY(%s) OR file_b = ANY(%s))"],
            [files, files],
            tenant_id,
        )
        query = sql.SQL(
            """
            SELECT file_a, file_b, frequency, last_seen_at
            FROM cortex_cochange_pairs
            WHERE {conditions}
            ORDER BY frequency DESC
            LIMIT %s
            """,
        ).format(
            conditions=sql.SQL(" AND ").join(
                sql.SQL(cast(LiteralString, condition)) for condition in scoped.conditions
            ),
        )
        return self._conn.execute(
            query,
            (*scoped.params, limit),
        ).fetchall()

    def test_cochanges_for_files(
        self,
        files: list[str],
        limit: int = 10,
        tenant_id: str | None = None,
    ) -> list[tuple[str, str, int, datetime | None]]:
        """Return only co-change counterparts that are conventional test paths."""
        if tenant_id is not None:
            return []  # pairs are global (no tenant written): a tenant gets none, unread (V6, P1)
        scoped = build_tenant_scope(
            [
                """(
                    (file_a = ANY(%s) AND (file_b LIKE 'tests/%%' OR file_b LIKE 'test/%%' OR file_b ~ '(^|/)test_[^/]+$' OR file_b ~ '(^|/)[^/]+_test\\.py$'))
                    OR
                    (file_b = ANY(%s) AND (file_a LIKE 'tests/%%' OR file_a LIKE 'test/%%' OR file_a ~ '(^|/)test_[^/]+$' OR file_a ~ '(^|/)[^/]+_test\\.py$'))
                )"""
            ],
            [files, files],
            tenant_id,
        )
        query = sql.SQL(
            """
            SELECT file_a, file_b, frequency, last_seen_at
            FROM cortex_cochange_pairs
            WHERE {conditions}
            ORDER BY frequency DESC, file_a ASC, file_b ASC
            LIMIT %s
            """
        ).format(
            conditions=sql.SQL(" AND ").join(
                sql.SQL(cast(LiteralString, condition)) for condition in scoped.conditions
            ),
        )
        return self._conn.execute(query, (*scoped.params, limit)).fetchall()

    def test_file_signals(
        self,
        scope: str | None = None,
        limit: int = 20,
        tenant_id: str | None = None,
    ) -> list[tuple[str, float | None, float | None, str | None, int | None, int | None]]:
        scope_pattern = f"%{scope}%" if scope else None
        file_conditions = ["file_path ILIKE '%test%'"]
        file_params: list[object] = []
        if scope_pattern:
            file_conditions.append("file_path ILIKE %s")
            file_params.append(scope_pattern)
        if tenant_id is not None:
            file_conditions.append("tenant_id = %s")
            file_params.append(tenant_id)
        file_params.append(limit)
        predicate = high_precision_defect_sql("d")
        query = sql.SQL(
            """
            SELECT
                file_path,
                churn_score,
                cochange_entropy,
                generated_kind,
                (
                    SELECT COUNT(DISTINCT g.sha)
                    FROM cortex_git_commits g
                    JOIN cortex_defect_corpus d ON d.sha = g.sha
                    WHERE g.files_changed && ARRAY[cortex_file_signals.file_path]
                      AND {predicate}
                ) AS defect_history_count,
                failure_count
            FROM cortex_file_signals
            WHERE {conditions}
            ORDER BY churn_score DESC
            LIMIT %s
            """,
        ).format(
            predicate=sql.SQL(cast(LiteralString, predicate)),
            conditions=sql.SQL(" AND ").join(
                sql.SQL(cast(LiteralString, condition)) for condition in file_conditions
            ),
        )
        return self._conn.execute(
            query,
            tuple(file_params),
        ).fetchall()

    def test_cochanges(
        self,
        scope: str | None = None,
        limit: int = 10,
        tenant_id: str | None = None,
    ) -> list[tuple[str, str, int]]:
        if tenant_id is not None:
            return []  # pairs are global (no tenant written): a tenant gets none, unread (V6, P1)
        scope_pattern = f"%{scope}%" if scope else None
        cochange_conditions = ["(file_a ILIKE '%test%' OR file_b ILIKE '%test%')"]
        cochange_params: list[object] = []
        if scope_pattern:
            cochange_conditions.append("(file_a ILIKE %s OR file_b ILIKE %s)")
            cochange_params.extend([scope_pattern, scope_pattern])
        cochange_params.append(limit)
        query = sql.SQL(
            """
            SELECT file_a, file_b, frequency
            FROM cortex_cochange_pairs
            WHERE {conditions}
            ORDER BY frequency DESC
            LIMIT %s
            """,
        ).format(
            conditions=sql.SQL(" AND ").join(
                sql.SQL(cast(LiteralString, condition)) for condition in cochange_conditions
            ),
        )
        return self._conn.execute(
            query,
            tuple(cochange_params),
        ).fetchall()
