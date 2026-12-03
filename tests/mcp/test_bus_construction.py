"""FastMCP registration contracts for the production bus."""

from __future__ import annotations


def test_bus_constructs_all_registered_modules():
    from chips.mcp.bus import create_bus

    app, registry = create_bus()

    assert app.name == "chips-cortex"
    assert registry.module_names
    assert "search_memory" in app._tool_manager._tools
    assert "get_recent_commits" in app._tool_manager._tools
