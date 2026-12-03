from datetime import datetime, timezone
from unittest.mock import Mock

from psycopg import sql

from chips.verifier.adverse_events import adverse_events_for_files


def test_tenant_query_uses_composed_sql_and_bound_parameters():
    conn = Mock()
    conn.execute.return_value.fetchall.return_value = []
    after = datetime(2026, 6, 1, tzinfo=timezone.utc)
    before = datetime(2026, 6, 30, tzinfo=timezone.utc)

    result = adverse_events_for_files(
        conn,
        ["src/target.py"],
        after,
        before,
        tenant_id="tenant-a",
    )

    assert result == []
    query, params = conn.execute.call_args.args
    assert isinstance(query, sql.Composed)
    assert params == (after, before, ["src/target.py"], "tenant-a")
