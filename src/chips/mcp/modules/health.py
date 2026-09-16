from __future__ import annotations

from typing import Callable

import psycopg
from mcp.server.fastmcp import FastMCP

from chips.mcp.tools.health import get_harvester_health as _get_harvester_health
from chips.mcp.tools.health import get_source_health as _get_source_health


class HealthModule:
    name = "health"

    def __init__(self, conn_factory: Callable[[], psycopg.Connection] | None = None) -> None:
        self._conn_factory = conn_factory

    def get_source_health(self) -> dict:
        return _get_source_health()

    def get_harvester_health(self) -> dict:
        if self._conn_factory is None:
            raise RuntimeError("harvester health requires a database connection")
        conn = self._conn_factory()
        try:
            return _get_harvester_health(conn)
        finally:
            conn.close()

    def register(self, app: FastMCP) -> None:
        app.tool()(self.get_source_health)
        app.tool()(self.get_harvester_health)
