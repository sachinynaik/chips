"""Explicit operator command for rebuilding derived harvester projections."""

from __future__ import annotations

import logging
import os
from uuid import UUID

import psycopg

from chips.harvester.ingestion import GitIngestion
from chips.harvester.projection_rebuild_controller import (
    HarvesterProjectionRebuildController,
)
from chips.harvester.status_repository import HarvesterStatusRepository
from chips.harvester.storage import PostgresHarvesterStore

logger = logging.getLogger(__name__)


def rebuild_harvester_projections(database_url: str) -> UUID:
    """Atomically rebuild derived projections and persist a durable run result."""
    connection = psycopg.connect(database_url)
    try:
        ingestion = GitIngestion(PostgresHarvesterStore(connection))
        status_repository = HarvesterStatusRepository(connection)
        return HarvesterProjectionRebuildController(ingestion, status_repository).rebuild()
    finally:
        connection.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    run_id = rebuild_harvester_projections(os.environ["CHIPS_DB_URL"])
    logger.info("Rebuilt derived harvester projections in run %s", run_id)
