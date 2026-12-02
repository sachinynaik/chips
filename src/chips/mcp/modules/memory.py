from __future__ import annotations

from typing import Any

from typing import Callable

import psycopg
from mcp.server.fastmcp import FastMCP

from chips.harvester.embedding import TextEmbedder, embedding_space_identity
from chips.mcp.tools.memory import search_memory as _search_memory


class MemoryModule:
    name = "memory"

    def __init__(
        self,
        conn_factory: Callable[[], psycopg.Connection],
        embedder: TextEmbedder,
    ) -> None:
        self._conn_factory = conn_factory
        self._embedder = embedder

    def search_memory(
        self,
        query: str,
        scope: str | None = None,
        limit: int = 10,
        tenant_id: str | None = None,
    ) -> list[dict[str, Any]]:
        from chips.tenant import require_tenant

        require_tenant(tenant_id)
        embedding = self._embedder.embed(query)
        conn = self._conn_factory()
        try:
            return _search_memory(
                conn,
                embedding,
                scope=scope,
                limit=limit,
                tenant_id=tenant_id,
                embedding_space=embedding_space_identity(self._embedder),
            )
        finally:
            conn.close()

    def register(self, app: FastMCP) -> None:
        # FastMCP/Pydantic cannot generate a structured root schema for a list.
        app.tool(structured_output=False)(self.search_memory)
