from dataclasses import dataclass, field
from uuid import UUID, uuid4

import pytest

from chips.harvester.embedding import E5HttpEmbedder, EmbeddingSpace, OllamaEmbedder
from chips.harvester.reembedding import MemoryReembedder


def _space() -> EmbeddingSpace:
    return EmbeddingSpace(
        provider="e5",
        model="intfloat/multilingual-e5-base",
        version="1.0.0",
        dimensions=3,
        metric="cosine",
        normalized=True,
        query_prefix="query: ",
        document_prefix="passage: ",
    )


@dataclass
class _Store:
    pending: list[tuple[UUID, str]]
    completed: list[
        tuple[list[tuple[UUID, str, list[float]]], dict[str, object]]
    ] = field(
        default_factory=list
    )

    def reembedding_batch(
        self, embedding_space: dict[str, object], limit: int
    ) -> list[tuple[UUID, str]]:
        return self.pending[:limit]

    def replace_embeddings(
        self,
        embeddings: list[tuple[UUID, str, list[float]]],
        embedding_space: dict[str, object],
    ) -> None:
        completed_ids = {memory_id for memory_id, _, _ in embeddings}
        self.pending = [row for row in self.pending if row[0] not in completed_ids]
        self.completed.append((embeddings, embedding_space))


def test_reembedder_processes_bounded_batches_until_target_space_is_complete() -> None:
    ids = [uuid4() for _ in range(3)]
    store = _Store([(ids[0], "one"), (ids[1], "two"), (ids[2], "three")])
    embedder = E5HttpEmbedder("http://embedding.local", _space())
    calls: list[list[str]] = []
    embedder.embed_batch = lambda texts: calls.append(list(texts)) or [
        [1.0, 0.0, 0.0] for _ in texts
    ]  # type: ignore[method-assign]

    processed = MemoryReembedder(store, embedder).run(batch_size=2)

    assert processed == 3
    assert calls == [["one", "two"], ["three"]]
    assert [len(batch[0]) for batch in store.completed] == [2, 1]
    assert all(batch[1] == _space().identity() for batch in store.completed)
    assert [content for _, content, _ in store.completed[0][0]] == ["one", "two"]


def test_reembedder_fails_before_writing_a_partial_batch_on_count_mismatch() -> None:
    store = _Store([(uuid4(), "one"), (uuid4(), "two")])
    embedder = E5HttpEmbedder("http://embedding.local", _space())
    embedder.embed_batch = lambda texts: [[1.0, 0.0, 0.0]]  # type: ignore[method-assign]

    with pytest.raises(ValueError, match="count"):
        MemoryReembedder(store, embedder).run(batch_size=2)

    assert store.completed == []


def test_reembedder_rejects_an_unproven_legacy_provider() -> None:
    store = _Store([])

    with pytest.raises(ValueError, match="embedding-space identity"):
        MemoryReembedder(
            store,
            OllamaEmbedder("http://ollama.local", "nomic-embed-text"),
        )
