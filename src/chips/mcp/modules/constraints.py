from __future__ import annotations

from typing import Callable

import psycopg
from mcp.server.fastmcp import FastMCP

from chips.mcp.tools.constraints import add_constraint as _add_constraint
from chips.mcp.tools.constraints import get_constraints as _get_constraints
from chips.mcp.tools.constraints import get_retire_suggestions as _get_retire_suggestions
from chips.mcp.tools.constraints import retire_constraint as _retire_constraint
from chips.mcp.tools.constraints import review_retire_suggestion as _review_retire_suggestion
from chips.mcp.tools.constraints import supersede_constraint as _supersede_constraint


class ConstraintsModule:
    name = "constraints"

    def __init__(self, conn_factory: Callable[[], psycopg.Connection]) -> None:
        self._conn_factory = conn_factory

    def get_constraints(
        self,
        scope: str | None = None,
        tenant_id: str | None = None,
    ) -> dict:
        from chips.tenant import require_tenant

        require_tenant(tenant_id)
        conn = self._conn_factory()
        try:
            return _get_constraints(conn, scope=scope, tenant_id=tenant_id)
        finally:
            conn.close()

    def add_constraint(
        self,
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
        from chips.tenant import require_tenant

        require_tenant(tenant_id)
        conn = self._conn_factory()
        try:
            return _add_constraint(
                conn,
                scope_pattern=scope_pattern,
                kind=kind,
                text=text,
                reason=reason,
                source_kind=source_kind,
                source_ref=source_ref,
                target=target,
                tenant_id=tenant_id,
            )
        finally:
            conn.close()

    def retire_constraint(
        self,
        constraint_id: str,
        tenant_id: str | None = None,
    ) -> dict:
        from chips.tenant import require_tenant

        require_tenant(tenant_id)
        conn = self._conn_factory()
        try:
            return _retire_constraint(conn, constraint_id=constraint_id, tenant_id=tenant_id)
        finally:
            conn.close()

    def supersede_constraint(
        self,
        superseded_constraint_id: str,
        replacement_constraint_id: str,
        source_ref: str,
        tenant_id: str | None = None,
    ) -> dict:
        from chips.tenant import require_tenant

        require_tenant(tenant_id)
        conn = self._conn_factory()
        try:
            return _supersede_constraint(
                conn,
                superseded_constraint_id=superseded_constraint_id,
                replacement_constraint_id=replacement_constraint_id,
                source_ref=source_ref,
                tenant_id=tenant_id,
            )
        finally:
            conn.close()

    def get_retire_suggestions(
        self,
        *,
        status: str = "pending",
        tenant_id: str | None = None,
        verifier_status: str | None = None,
    ) -> dict:
        from chips.tenant import require_tenant

        require_tenant(tenant_id)
        conn = self._conn_factory()
        try:
            return _get_retire_suggestions(
                conn,
                status=status,
                tenant_id=tenant_id,
                verifier_status=verifier_status,
            )
        finally:
            conn.close()

    def review_retire_suggestion(
        self,
        *,
        suggestion_id: str,
        resolution: str,
        tenant_id: str | None = None,
    ) -> dict:
        from chips.tenant import require_tenant

        require_tenant(tenant_id)
        conn = self._conn_factory()
        try:
            return _review_retire_suggestion(
                conn,
                suggestion_id=suggestion_id,
                resolution=resolution,
                tenant_id=tenant_id,
            )
        finally:
            conn.close()

    def register(self, app: FastMCP) -> None:
        app.tool()(self.get_constraints)
        app.tool()(self.add_constraint)
        app.tool()(self.retire_constraint)
        app.tool()(self.supersede_constraint)
        app.tool()(self.get_retire_suggestions)
        app.tool()(self.review_retire_suggestion)
