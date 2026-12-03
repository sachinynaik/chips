import json
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from chips.memory.models import MemoryRecord, MemoryType
from chips.memory.repository import MemoryRepository


def _repository() -> tuple[MemoryRepository, MagicMock]:
    connection = MagicMock()
    with patch("chips.memory.repository.register_vector"):
        return MemoryRepository(connection), connection


def _record(**overrides: object) -> MemoryRecord:
    values: dict[str, object] = {
        "type": MemoryType.LESSON,
        "scope": "compiler",
        "content": "Use the evidence bundle when compiling a brief.",
        "source": "abc123",
        "embedding": [0.0, 1.0, 0.0],
    }
    values.update(overrides)
    return MemoryRecord(**values)  # type: ignore[arg-type]


def _space() -> dict[str, object]:
    return {
        "provider": "e5",
        "model": "intfloat/multilingual-e5-base",
        "version": "1.0.0",
        "dimensions": 768,
        "metric": "cosine",
        "normalized": True,
        "query_prefix": "query: ",
        "document_prefix": "passage: ",
    }


def test_insert_persists_canonical_embedding_space_identity() -> None:
    repository, connection = _repository()
    connection.execute.return_value.fetchone.return_value = (uuid4(),)

    repository.insert(_record(embedding_space=_space()))

    query, params = connection.execute.call_args[0]
    assert "embedding_space" in str(query)
    assert json.loads(params[-2]) == _space()


def test_semantic_search_limits_results_to_the_requested_embedding_space() -> None:
    repository, connection = _repository()
    connection.execute.return_value.fetchall.return_value = []
    embedding = [0.1] * 768

    repository.semantic_search(
        query_embedding=embedding,
        embedding_space=_space(),
        limit=5,
    )

    _, params = connection.execute.call_args[0]
    assert params == (json.dumps(_space(), sort_keys=True), embedding, 5)


def test_semantic_search_limits_legacy_queries_to_unproven_legacy_rows() -> None:
    repository, connection = _repository()
    connection.execute.return_value.fetchall.return_value = []
    embedding = [0.1] * 768

    repository.semantic_search(query_embedding=embedding, limit=5)

    _, params = connection.execute.call_args[0]
    assert params == (embedding, 5)


def test_reembedding_batch_selects_rows_outside_or_incomplete_in_the_target_space() -> None:
    repository, connection = _repository()
    memory_id = uuid4()
    connection.execute.return_value.fetchall.return_value = [
        (memory_id, "Rebuild this memory vector.")
    ]

    batch = repository.reembedding_batch(_space(), limit=2)

    assert batch == [(memory_id, "Rebuild this memory vector.")]
    query, params = connection.execute.call_args[0]
    assert "IS DISTINCT FROM" in query
    assert "embedding IS NULL" in query
    assert params == (json.dumps(_space(), sort_keys=True), 2)


def test_replace_embeddings_commits_a_completed_batch_with_its_space_identity() -> None:
    repository, connection = _repository()
    memory_id = uuid4()
    connection.cursor.return_value.execute.return_value.fetchone.return_value = (memory_id,)

    repository.replace_embeddings(
        [(memory_id, "Current source text", [0.0, 1.0, 0.0])],
        _space(),
    )

    query, params = connection.cursor.return_value.execute.call_args[0]
    assert "embedding_space" in query
    assert "content = %s" in query
    assert params == (
        [0.0, 1.0, 0.0],
        json.dumps(_space(), sort_keys=True),
        memory_id,
        "Current source text",
    )
    connection.commit.assert_called_once_with()


def test_replace_embeddings_rolls_back_the_batch_when_content_changed() -> None:
    repository, connection = _repository()
    connection.cursor.return_value.execute.return_value.fetchone.return_value = None

    with pytest.raises(ValueError, match="content changed"):
        repository.replace_embeddings(
            [(uuid4(), "stale source text", [0.0, 1.0, 0.0])],
            _space(),
        )

    connection.rollback.assert_called_once_with()
    connection.commit.assert_not_called()


def test_embedding_corpus_state_counts_only_active_target_space_rows() -> None:
    repository, connection = _repository()
    connection.execute.return_value.fetchone.return_value = (4, 1)

    state = repository.embedding_corpus_state(_space())

    assert state.active_records == 4
    assert state.matching_records == 1
    query, params = connection.execute.call_args[0]
    assert "archived_at IS NULL" in query
    assert (
        "embedding_space = %s::jsonb AND embedding IS NOT NULL"
        in " ".join(query.split())
    )
    assert params == (json.dumps(_space(), sort_keys=True),)
