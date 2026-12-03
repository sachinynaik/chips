from __future__ import annotations

from unittest.mock import MagicMock, patch
from uuid import uuid4

from chips.ops.rebuild_harvester_projections import rebuild_harvester_projections


def test_rebuild_harvester_projections_composes_one_connection_and_closes_it() -> None:
    connection = MagicMock()
    run_id = uuid4()

    with (
        patch("chips.ops.rebuild_harvester_projections.psycopg.connect", return_value=connection),
        patch("chips.ops.rebuild_harvester_projections.PostgresHarvesterStore") as store,
        patch("chips.ops.rebuild_harvester_projections.GitIngestion") as ingestion,
        patch("chips.ops.rebuild_harvester_projections.HarvesterStatusRepository") as status,
        patch(
            "chips.ops.rebuild_harvester_projections.HarvesterProjectionRebuildController"
        ) as controller,
    ):
        controller.return_value.rebuild.return_value = run_id

        result = rebuild_harvester_projections("postgresql://chips")

    assert result == run_id
    store.assert_called_once_with(connection)
    ingestion.assert_called_once_with(store.return_value)
    status.assert_called_once_with(connection)
    controller.assert_called_once_with(ingestion.return_value, status.return_value)
    connection.close.assert_called_once_with()
