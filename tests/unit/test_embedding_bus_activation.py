from __future__ import annotations

from unittest.mock import MagicMock, patch

import psycopg
import pytest

from chips.harvester.embedding import E5HttpEmbedder, EmbeddingSpace
from chips.memory.embedding_readiness import (
    EmbeddingCorpusState,
    EmbeddingSpaceNotReadyError,
)
from chips.mcp.bus import create_bus


def _provider() -> E5HttpEmbedder:
    return E5HttpEmbedder(
        "http://embedding.local",
        EmbeddingSpace(
            provider="e5",
            model="intfloat/multilingual-e5-base",
            version="1.0.0",
            dimensions=768,
            metric="cosine",
            normalized=True,
            query_prefix="query: ",
            document_prefix="passage: ",
        ),
    )


def test_bus_rejects_e5_activation_while_active_memory_is_unconverted() -> None:
    connection = MagicMock()
    repository = MagicMock()
    repository.embedding_corpus_state.return_value = EmbeddingCorpusState(3, 1)

    with (
        patch("chips.mcp.bus.MemoryRepository", return_value=repository),
        pytest.raises(EmbeddingSpaceNotReadyError, match="2 active memory records"),
    ):
        create_bus(
            conn_factory=lambda: connection,
            embedder=_provider(),
            compressor=MagicMock(),
            policy_loader=MagicMock(),
        )

    connection.close.assert_called_once_with()


def test_bus_allows_e5_activation_for_empty_or_fully_converted_memory() -> None:
    connection = MagicMock()
    repository = MagicMock()
    repository.embedding_corpus_state.return_value = EmbeddingCorpusState(0, 0)

    with patch("chips.mcp.bus.MemoryRepository", return_value=repository):
        _, registry = create_bus(
            conn_factory=lambda: connection,
            embedder=_provider(),
            compressor=MagicMock(),
            policy_loader=MagicMock(),
        )

    assert "brief" in registry.module_names
    connection.close.assert_called_once_with()


def test_bus_explains_when_embedding_space_migration_is_missing() -> None:
    connection = MagicMock()
    repository = MagicMock()
    repository.embedding_corpus_state.side_effect = psycopg.errors.UndefinedColumn(
        "embedding_space"
    )

    with (
        patch("chips.mcp.bus.MemoryRepository", return_value=repository),
        pytest.raises(EmbeddingSpaceNotReadyError, match="migration 030"),
    ):
        create_bus(
            conn_factory=lambda: connection,
            embedder=_provider(),
            compressor=MagicMock(),
            policy_loader=MagicMock(),
        )

    connection.close.assert_called_once_with()
