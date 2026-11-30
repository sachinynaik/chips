from __future__ import annotations

import uuid
from unittest.mock import MagicMock

from chips.mcp.tools.briefs import get_brief, record_outcome


def test_get_brief_includes_agent_edited_files():
    brief_id = str(uuid.uuid4())
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (
        brief_id,
        "fix auth crash",
        "auth",
        "2026-05-01T00:00:00+00:00",
        150,
        "context text",
        "success",
        "2026-05-01T01:00:00+00:00",
        ["src/auth.py", "src/pay.py"],
    )

    result = get_brief(conn, brief_id)

    assert result["agent_edited_files"] == ["src/auth.py", "src/pay.py"]


def test_record_outcome_updates_agent_edited_files_when_provided():
    brief_id = str(uuid.uuid4())
    conn = MagicMock()
    row = MagicMock()
    row.rowcount = 1
    conn.execute.return_value = row

    result = record_outcome(
        conn,
        brief_id,
        "success",
        edited_files=["src/auth.py", "src/pay.py"],
    )

    assert result["status"] == "ok"
    query, params = conn.execute.call_args[0]
    sql = query.as_string(None)
    assert "agent_edited_files" in sql
    assert params[1] == ["src/auth.py", "src/pay.py"]


def test_record_outcome_uses_existing_sql_shape_when_no_edited_files():
    brief_id = str(uuid.uuid4())
    conn = MagicMock()
    row = MagicMock()
    row.rowcount = 1
    conn.execute.return_value = row

    record_outcome(conn, brief_id, "partial", notes="ran out of context")

    query, params = conn.execute.call_args[0]
    sql = query.as_string(None)
    assert "agent_edited_files" not in sql
    assert params == ("partial", "ran out of context", "ran out of context", brief_id)
