"""Explicit, resumable operator command for rebuilding memory embeddings."""

from __future__ import annotations

import logging
import os

import psycopg

from chips.harvester.embedding import create_embedding_provider
from chips.harvester.reembedding import MemoryReembedder
from chips.memory.repository import MemoryRepository

logger = logging.getLogger(__name__)


def reembed_memories(database_url: str, batch_size: int = 64) -> int:
    """Rebuild derived memory vectors under the configured embedding identity."""
    connection = psycopg.connect(database_url)
    try:
        provider = create_embedding_provider()
        repository = MemoryRepository(connection)
        return MemoryReembedder(repository, provider).run(batch_size=batch_size)
    finally:
        connection.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    database_url = os.environ["CHIPS_DB_URL"]
    batch_size = int(os.getenv("CHIPS_REEMBED_BATCH_SIZE", "64"))
    processed = reembed_memories(database_url, batch_size=batch_size)
    logger.info("Re-embedded %d memory records", processed)


if __name__ == "__main__":
    main()
