"""Tenant-boundary policy for public MCP tools.

Operational health is intentionally global in the current single-repository
deployment model.  All other public operations accept tenant-scoped state and
must be guarded before they reach persistence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from chips.tenant import require_tenant


ToolScope = Literal["tenant", "global_operational", "global_configuration"]


@dataclass(frozen=True)
class ToolTenantBoundary:
    """The scope and enforcement rule for one public MCP operation."""

    scope: ToolScope
    reason: str


_TENANT = ToolTenantBoundary(
    scope="tenant",
    reason="The operation reads or changes tenant-scoped context state.",
)
_GLOBAL_OPERATIONAL = ToolTenantBoundary(
    scope="global_operational",
    reason=(
        "The operation reports process or repository health only; it must not "
        "expose tenant content."
    ),
)
_GLOBAL_CONFIGURATION = ToolTenantBoundary(
    scope="global_configuration",
    reason=(
        "The operation returns process configuration (policy files) or a static "
        "stub; it reads no tenant-scoped rows and takes no tenant_id."
    ),
)


PUBLIC_TOOL_TENANT_BOUNDARIES: dict[str, ToolTenantBoundary] = {
    "get_context_brief": _TENANT,
    "submit_brief_feedback": _TENANT,
    "get_constraints": _TENANT,
    "add_constraint": _TENANT,
    "retire_constraint": _TENANT,
    "supersede_constraint": _TENANT,
    "get_retire_suggestions": _TENANT,
    "review_retire_suggestion": _TENANT,
    "submit_hypotheses": _TENANT,
    "get_constraint_candidates": _TENANT,
    "review_constraint_candidate": _TENANT,
    "get_source_health": _GLOBAL_OPERATIONAL,
    "get_harvester_health": _GLOBAL_OPERATIONAL,
    # V6: served by the production bus (chips.mcp.bus) only.
    "get_brief": _TENANT,
    "record_outcome": _TENANT,
    "submit_verification_result": _TENANT,
    "submit_brief_review": _TENANT,
    "backfill_learning_replay": _TENANT,
    "get_verification_lifecycle": _TENANT,
    "get_contracts": _TENANT,
    "get_diffs": _TENANT,
    "get_test_context": _TENANT,
    "search_memory": _TENANT,
    "get_recent_commits": _TENANT,
    "get_policy": _GLOBAL_CONFIGURATION,
    "get_runtime_context": _GLOBAL_CONFIGURATION,
    "get_workflow_state": _GLOBAL_CONFIGURATION,
}


def tenant_boundary_for(tool_name: str) -> ToolTenantBoundary:
    """Return a declared public-tool boundary or reject an unclassified tool."""

    try:
        return PUBLIC_TOOL_TENANT_BOUNDARIES[tool_name]
    except KeyError as exc:
        raise ValueError(f"public MCP tool has no tenant-boundary classification: {tool_name}") from exc


def enforce_tenant_boundary(tool_name: str, tenant_id: str | None) -> None:
    """Apply strict tenant enforcement only to tenant-scoped operations.

    This is deliberately not an authentication mechanism.  It centralizes the
    current tool-level contract while an authenticated identity resolver remains
    a separate launch-gated integration.
    """

    if tenant_boundary_for(tool_name).scope == "tenant":
        require_tenant(tenant_id)
