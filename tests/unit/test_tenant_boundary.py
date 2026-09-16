from __future__ import annotations

import ast
from pathlib import Path

import pytest

from chips.mcp.tenant_boundary import (
    PUBLIC_TOOL_TENANT_BOUNDARIES,
    enforce_tenant_boundary,
    tenant_boundary_for,
)


PUBLIC_MCP_TOOLS = {
    "get_context_brief",
    "submit_brief_feedback",
    "get_source_health",
    "get_harvester_health",
    "get_constraints",
    "add_constraint",
    "retire_constraint",
    "supersede_constraint",
    "get_retire_suggestions",
    "review_retire_suggestion",
    "submit_hypotheses",
    "get_constraint_candidates",
    "review_constraint_candidate",
}


def test_every_public_mcp_tool_has_one_explicit_tenant_boundary() -> None:
    assert set(PUBLIC_TOOL_TENANT_BOUNDARIES) == PUBLIC_MCP_TOOLS


def test_tenant_boundary_registry_covers_every_public_server_tool() -> None:
    server_path = Path(__file__).parents[2] / "src" / "chips" / "mcp" / "server.py"
    module = ast.parse(server_path.read_text(encoding="utf-8"))
    public_functions = {
        node.name
        for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in PUBLIC_MCP_TOOLS
    }

    assert set(PUBLIC_TOOL_TENANT_BOUNDARIES) == public_functions


def test_public_server_tools_follow_their_declared_tenant_boundary() -> None:
    server_path = Path(__file__).parents[2] / "src" / "chips" / "mcp" / "server.py"
    module = ast.parse(server_path.read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in PUBLIC_TOOL_TENANT_BOUNDARIES
    }

    for tool_name, boundary in PUBLIC_TOOL_TENANT_BOUNDARIES.items():
        calls = {
            node.func.id
            for node in ast.walk(functions[tool_name])
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        if boundary.scope == "tenant":
            assert "require_tenant" in calls, tool_name
        else:
            assert "require_tenant" not in calls, tool_name


def test_health_tools_are_explicitly_global_operational_only() -> None:
    assert tenant_boundary_for("get_source_health").scope == "global_operational"
    assert tenant_boundary_for("get_harvester_health").scope == "global_operational"


@pytest.mark.parametrize(
    "tool_name",
    sorted(PUBLIC_MCP_TOOLS - {"get_source_health", "get_harvester_health"}),
)
def test_tenant_scoped_tools_fail_closed_when_strict_tenant_mode_is_enabled(
    monkeypatch: pytest.MonkeyPatch,
    tool_name: str,
) -> None:
    monkeypatch.setenv("CHIPS_REQUIRE_TENANT_ID", "1")

    with pytest.raises(ValueError, match="tenant_id is required"):
        enforce_tenant_boundary(tool_name, None)


@pytest.mark.parametrize("tool_name", ["get_source_health", "get_harvester_health"])
def test_global_operational_tools_do_not_require_a_tenant(
    monkeypatch: pytest.MonkeyPatch,
    tool_name: str,
) -> None:
    monkeypatch.setenv("CHIPS_REQUIRE_TENANT_ID", "1")

    enforce_tenant_boundary(tool_name, None)


def test_unclassified_tool_is_rejected() -> None:
    with pytest.raises(ValueError, match="no tenant-boundary classification"):
        enforce_tenant_boundary("unregistered_tool", "tenant-a")
