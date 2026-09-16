from __future__ import annotations
import json
from collections.abc import Mapping
from uuid import UUID

import psycopg
from psycopg import sql
from pgvector.psycopg import register_vector

from chips.memory.embedding_readiness import EmbeddingCorpusState
from chips.memory.models import MemoryRecord, MemoryType

__all__ = ["MemoryRepository", "MemoryRecord", "MemoryType"]


class MemoryRepository:
    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn
        register_vector(conn)

    def insert(self, record: MemoryRecord) -> UUID:
        row = self._conn.execute(
            """
            INSERT INTO cortex_memories
                (type, scope, content, tags, evidence_refs, confidence,
                 source, author, embedding, tenant_id, embedding_space,
                 structured_findings)
            VALUES
                (%s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
            RETURNING id
            """,
            (
                str(record.type),
                record.scope,
                record.content,
                record.tags,
                json.dumps(record.evidence_refs),
                record.confidence,
                record.source,
                record.author,
                record.embedding,
                record.tenant_id,
                _embedding_space_payload(record.embedding_space),
                json.dumps(record.structured_findings),
            ),
        ).fetchone()
        assert row is not None
        return row[0]

    def get(self, memory_id: UUID, tenant_id: str | None = None) -> MemoryRecord | None:
        from chips.tenant import build_tenant_scope

        scoped = build_tenant_scope(
            ["id = %s", "archived_at IS NULL"],
            [memory_id],
            tenant_id,
        )
        conditions = [sql.SQL("id = %s"), sql.SQL("archived_at IS NULL")]
        if tenant_id is not None:
            conditions.append(sql.SQL("tenant_id = %s"))
        row = self._conn.execute(
            sql.SQL("""
            SELECT id, type, scope, content, tags, evidence_refs,
                   confidence, source, author, created_at, updated_at,
                   archived_at, tenant_id, embedding, structured_findings,
                   embedding_space
            FROM cortex_memories
            WHERE {}
            """).format(sql.SQL(" AND ").join(conditions)),
            tuple(scoped.params),
        ).fetchone()
        return self._row_to_record(row) if row else None

    def archive(self, memory_id: UUID) -> None:
        self._conn.execute(
            "UPDATE cortex_memories SET archived_at = now() WHERE id = %s",
            (memory_id,),
        )

    def list_by_scope(self, scope: str, tenant_id: str | None = None) -> list[MemoryRecord]:
        from chips.tenant import build_tenant_scope

        scoped = build_tenant_scope(
            ["scope = %s", "archived_at IS NULL"],
            [scope],
            tenant_id,
        )
        conditions = [sql.SQL("scope = %s"), sql.SQL("archived_at IS NULL")]
        if tenant_id is not None:
            conditions.append(sql.SQL("tenant_id = %s"))
        rows = self._conn.execute(
            sql.SQL("""
            SELECT id, type, scope, content, tags, evidence_refs,
                   confidence, source, author, created_at, updated_at,
                   archived_at, tenant_id, embedding, structured_findings,
                   embedding_space
            FROM cortex_memories
            WHERE {}
            ORDER BY created_at DESC
            """).format(sql.SQL(" AND ").join(conditions)),
            tuple(scoped.params),
        ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def semantic_search(
        self,
        query_embedding: list[float],
        limit: int = 10,
        scope: str | None = None,
        tenant_id: str | None = None,
        embedding_space: Mapping[str, object] | None = None,
    ) -> list[MemoryRecord]:
        from chips.tenant import build_tenant_scope

        conditions = ["embedding IS NOT NULL", "archived_at IS NULL"]
        params: list = []
        if embedding_space is None:
            conditions.append("embedding_space IS NULL")
        else:
            conditions.append("embedding_space = %s::jsonb")
            params.append(_embedding_space_payload(embedding_space))
        if scope:
            conditions.append("scope = %s")
            params.append(scope)
        scoped = build_tenant_scope(conditions, params, tenant_id)
        scoped.params.extend([query_embedding, limit])
        query_conditions = [
            sql.SQL("embedding IS NOT NULL"),
            sql.SQL("archived_at IS NULL"),
        ]
        if embedding_space is None:
            query_conditions.append(sql.SQL("embedding_space IS NULL"))
        else:
            query_conditions.append(sql.SQL("embedding_space = %s::jsonb"))
        if scope:
            query_conditions.append(sql.SQL("scope = %s"))
        if tenant_id is not None:
            query_conditions.append(sql.SQL("tenant_id = %s"))

        rows = self._conn.execute(
            sql.SQL("""
            SELECT id, type, scope, content, tags, evidence_refs,
                   confidence, source, author, created_at, updated_at,
                   archived_at, tenant_id, embedding, structured_findings,
                   embedding_space
            FROM cortex_memories
            WHERE {}
            ORDER BY embedding <=> %s::vector
            LIMIT %s
            """).format(sql.SQL(" AND ").join(query_conditions)),
            tuple(scoped.params),
        ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def reembedding_batch(
        self, embedding_space: Mapping[str, object], limit: int
    ) -> list[tuple[UUID, str]]:
        """Return active memories whose derived vector is not in the target space."""
        if limit < 1:
            raise ValueError("limit must be at least one")
        payload = _embedding_space_payload(embedding_space)
        assert payload is not None
        rows = self._conn.execute(
            """
            SELECT id, content
            FROM cortex_memories
            WHERE archived_at IS NULL
              AND (
                  embedding_space IS DISTINCT FROM %s::jsonb
                  OR embedding IS NULL
              )
            ORDER BY id
            LIMIT %s
            """,
            (payload, limit),
        ).fetchall()
        return [(row[0], row[1]) for row in rows]

    def embedding_corpus_state(
        self, embedding_space: Mapping[str, object]
    ) -> EmbeddingCorpusState:
        """Count active records that are compatible with one embedding space."""
        payload = _embedding_space_payload(embedding_space)
        assert payload is not None
        row = self._conn.execute(
            """
            SELECT COUNT(*),
                   COUNT(*) FILTER (
                       WHERE embedding_space = %s::jsonb
                         AND embedding IS NOT NULL
                   )
            FROM cortex_memories
            WHERE archived_at IS NULL
            """,
            (payload,),
        ).fetchone()
        assert row is not None
        return EmbeddingCorpusState(
            active_records=int(row[0]),
            matching_records=int(row[1]),
        )

    def replace_embeddings(
        self,
        embeddings: list[tuple[UUID, str, list[float]]],
        embedding_space: Mapping[str, object],
    ) -> None:
        """Persist one completed re-embedding batch and make it resumable."""
        if not embeddings:
            return
        payload = _embedding_space_payload(embedding_space)
        assert payload is not None
        cursor = self._conn.cursor()
        try:
            for memory_id, content, vector in embeddings:
                row = cursor.execute(
                    """
                    UPDATE cortex_memories
                    SET embedding = %s,
                        embedding_space = %s::jsonb,
                        updated_at = now()
                    WHERE id = %s
                      AND content = %s
                      AND archived_at IS NULL
                    RETURNING id
                    """,
                    (vector, payload, memory_id, content),
                ).fetchone()
                if row is None:
                    raise ValueError("memory content changed during re-embedding")
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    @staticmethod
    def _row_to_record(row: tuple) -> MemoryRecord:
        if len(row) == 15:
            (
                id_, type_, scope, content, tags, evidence_refs,
                confidence, source, author, created_at, updated_at,
                archived_at, tenant_id, embedding, structured_findings_,
            ) = row
            embedding_space = None
        else:
            (
                id_, type_, scope, content, tags, evidence_refs,
                confidence, source, author, created_at, updated_at,
                archived_at, tenant_id, embedding, structured_findings_, embedding_space,
            ) = row
        return MemoryRecord(
            id=id_,
            type=MemoryType(type_),
            scope=scope,
            content=content,
            tags=list(tags) if tags else [],
            evidence_refs=evidence_refs if evidence_refs else [],
            confidence=confidence,
            source=source,
            author=author,
            created_at=created_at,
            updated_at=updated_at,
            archived_at=archived_at,
            tenant_id=tenant_id,
            embedding=list(embedding) if embedding is not None else None,
            structured_findings=structured_findings_ if structured_findings_ else {},
            embedding_space=embedding_space,
        )


def _embedding_space_payload(
    embedding_space: Mapping[str, object] | None,
) -> str | None:
    if embedding_space is None:
        return None
    return json.dumps(dict(embedding_space), sort_keys=True)
