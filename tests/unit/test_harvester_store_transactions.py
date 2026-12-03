from __future__ import annotations

from unittest.mock import MagicMock

from chips.harvester.storage import PostgresHarvesterStore


def test_clear_derived_tables_leaves_transaction_commit_to_the_rebuild_caller() -> None:
    conn = MagicMock()
    store = PostgresHarvesterStore(conn)

    store.clear_derived_tables()

    assert conn.execute.call_count == 4
    conn.commit.assert_not_called()
