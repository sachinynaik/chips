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

# V6: tools the production bus (chips.mcp.bus) serves beyond the legacy server.
BUS_ONLY_TOOLS = {
    "get_brief",
    "record_outcome",
    "submit_verification_result",
    "submit_brief_review",
    "backfill_learning_replay",
    "get_verification_lifecycle",
    "get_contracts",
    "get_diffs",
    "get_test_context",
    "search_memory",
    "get_recent_commits",
    "get_policy",
    "get_runtime_context",
    "get_workflow_state",
}
MODULES_DIR = Path(__file__).parents[2] / "src" / "chips" / "mcp" / "modules"


def _bus_tools() -> dict[str, ast.FunctionDef]:
    """Every method a bus module's register() passes to app.tool(...), by name."""
    tools: dict[str, ast.FunctionDef] = {}
    for path in sorted(MODULES_DIR.glob("*.py")):
        module = ast.parse(path.read_text(encoding="utf-8"))
        for cls in (node for node in module.body if isinstance(node, ast.ClassDef)):
            methods = {
                node.name: node for node in cls.body if isinstance(node, ast.FunctionDef)
            }
            register = methods.get("register")
            if register is None:
                continue
            for call in (n for n in ast.walk(register) if isinstance(n, ast.Call)):
                for arg in call.args:
                    if (
                        isinstance(arg, ast.Attribute)
                        and isinstance(arg.value, ast.Name)
                        and arg.value.id == "self"
                    ):
                        assert arg.attr not in tools, f"tool registered twice: {arg.attr}"
                        tools[arg.attr] = methods[arg.attr]
    return tools


def test_every_public_mcp_tool_has_one_explicit_tenant_boundary() -> None:
    assert set(PUBLIC_TOOL_TENANT_BOUNDARIES) == PUBLIC_MCP_TOOLS | BUS_ONLY_TOOLS


def test_tenant_boundary_registry_covers_every_bus_served_tool() -> None:
    assert set(_bus_tools()) == set(PUBLIC_TOOL_TENANT_BOUNDARIES)


def test_bus_served_tools_follow_their_declared_tenant_boundary() -> None:
    for tool_name, function in _bus_tools().items():
        calls = {
            node.func.id
            for node in ast.walk(function)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        parameters = {arg.arg for arg in [*function.args.args, *function.args.kwonlyargs]}
        if tenant_boundary_for(tool_name).scope == "tenant":
            assert "require_tenant" in calls, tool_name
            assert "tenant_id" in parameters, tool_name
        else:
            assert "require_tenant" not in calls, tool_name
            assert "tenant_id" not in parameters, tool_name


def test_tenant_boundary_registry_covers_every_public_server_tool() -> None:
    server_path = Path(__file__).parents[2] / "src" / "chips" / "mcp" / "server.py"
    module = ast.parse(server_path.read_text(encoding="utf-8"))
    public_functions = {
        node.name
        for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in PUBLIC_MCP_TOOLS
    }

    assert public_functions == PUBLIC_MCP_TOOLS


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
        if tool_name not in functions:
            continue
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
    sorted(
        name
        for name in PUBLIC_MCP_TOOLS | BUS_ONLY_TOOLS
        if name
        not in {
            "get_source_health",
            "get_harvester_health",
            "get_policy",
            "get_runtime_context",
            "get_workflow_state",
        }
    ),
)
def test_tenant_scoped_tools_fail_closed_when_strict_tenant_mode_is_enabled(
    monkeypatch: pytest.MonkeyPatch,
    tool_name: str,
) -> None:
    monkeypatch.setenv("CHIPS_REQUIRE_TENANT_ID", "1")

    with pytest.raises(ValueError, match="tenant_id is required"):
        enforce_tenant_boundary(tool_name, None)


@pytest.mark.parametrize(
    "tool_name",
    [
        "get_source_health",
        "get_harvester_health",
        "get_policy",
        "get_runtime_context",
        "get_workflow_state",
    ],
)
def test_global_operational_tools_do_not_require_a_tenant(
    monkeypatch: pytest.MonkeyPatch,
    tool_name: str,
) -> None:
    monkeypatch.setenv("CHIPS_REQUIRE_TENANT_ID", "1")

    enforce_tenant_boundary(tool_name, None)


def test_unclassified_tool_is_rejected() -> None:
    with pytest.raises(ValueError, match="no tenant-boundary classification"):
        enforce_tenant_boundary("unregistered_tool", "tenant-a")
