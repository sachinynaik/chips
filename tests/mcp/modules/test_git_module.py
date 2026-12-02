"""RED: GitModule tests."""
from unittest.mock import MagicMock, patch


def test_git_module_name():
    from chips.mcp.modules.git import GitModule
    assert GitModule(conn_factory=MagicMock()).name == "git"


def test_get_recent_commits_delegates_to_db():
    from chips.mcp.modules.git import GitModule
    fake = [{"sha": "abc", "message": "fix auth", "files_changed": [], "cochange_pairs": []}]

    with patch("chips.mcp.modules.git._get_recent_commits", return_value=fake) as mock_git:
        module = GitModule(conn_factory=MagicMock())
        result = module.get_recent_commits(limit=5)

    mock_git.assert_called_once()
    assert result == fake


def test_get_recent_commits_passes_limit():
    from chips.mcp.modules.git import GitModule

    with patch("chips.mcp.modules.git._get_recent_commits", return_value=[]) as mock_git:
        module = GitModule(conn_factory=MagicMock())
        module.get_recent_commits(limit=3)

    _, kwargs = mock_git.call_args
    assert kwargs["limit"] == 3


def test_git_module_register_adds_tool_to_app():
    from chips.mcp.modules.git import GitModule
    from mcp.server.fastmcp import FastMCP
    app = FastMCP("test")
    GitModule(conn_factory=MagicMock()).register(app)
    assert "get_recent_commits" in list(app._tool_manager._tools.keys())


def test_get_recent_commits_filters_commits_by_tenant_and_withholds_global_pairs():
    # V6: the bus serves this tool; tenant-scoped rows must not cross tenants.
    from chips.mcp.tools.git import get_recent_commits

    conn = MagicMock()
    commit_rows = MagicMock()
    commit_rows.fetchall.return_value = [("abc", "me", None, "fix", ["src/a.py"])]
    pair_rows = MagicMock()
    pair_rows.fetchall.return_value = []
    conn.execute.side_effect = [commit_rows, pair_rows]

    results = get_recent_commits(conn, limit=4, tenant_id="tenant-a")

    commit_sql, commit_params = conn.execute.call_args_list[0].args
    assert "tenant_id = %s" in str(commit_sql)
    assert commit_params == ("tenant-a", 4)
    # Review round 2: cortex_cochange_pairs is global (no tenant written), so a
    # tenant caller must not read it at all: matching paths would disclose
    # other tenants' co-change counts. Pairs stay empty until they are scoped.
    assert conn.execute.call_count == 1
    assert results[0]["cochange_pairs"] == []


def test_get_recent_commits_module_passes_tenant_and_fails_closed(monkeypatch):
    from chips.mcp.modules.git import GitModule
    import pytest

    with patch("chips.mcp.modules.git._get_recent_commits", return_value=[]) as mock_git:
        GitModule(conn_factory=MagicMock()).get_recent_commits(limit=2, tenant_id="tenant-a")
    assert mock_git.call_args.kwargs["tenant_id"] == "tenant-a"

    monkeypatch.setenv("CHIPS_REQUIRE_TENANT_ID", "1")
    with pytest.raises(ValueError, match="tenant_id is required"):
        GitModule(conn_factory=MagicMock()).get_recent_commits(limit=2)
