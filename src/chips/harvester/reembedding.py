"""Resumable rebuilding of derived memory vectors in one embedding space."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from chips.harvester.embedding import TextEmbedder, embedding_space_identity


class MemoryEmbeddingStore(Protocol):
    """The narrow persistence contract required for a restart-safe re-embedding run."""

    def reembedding_batch(
        self, embedding_space: dict[str, object], limit: int
    ) -> list[tuple[UUID, str]]: ...

    def replace_embeddings(
        self,
        embeddings: list[tuple[UUID, str, list[float]]],
        embedding_space: dict[str, object],
    ) -> None: ...


class MemoryReembedder:
    """Rebuild vectors from lossless memory content in fixed, resumable batches."""

    def __init__(self, store: MemoryEmbeddingStore, embedder: TextEmbedder) -> None:
        embedding_space = embedding_space_identity(embedder)
        if embedding_space is None:
            raise ValueError("re-embedding requires an explicit embedding-space identity")
        self._store = store
        self._embedder = embedder
        self._embedding_space = embedding_space

    def run(self, batch_size: int = 64) -> int:
        if batch_size < 1:
            raise ValueError("batch_size must be at least one")

        processed = 0
        while batch := self._store.reembedding_batch(self._embedding_space, batch_size):
            vectors = self._embedder.embed_batch([content for _, content in batch])
            if len(vectors) != len(batch):
                raise ValueError("embedding response count does not match re-embedding batch")
            self._store.replace_embeddings(
                [
                    (memory_id, content, vector)
                    for (memory_id, content), vector in zip(batch, vectors, strict=True)
                ],
                self._embedding_space,
            )
            processed += len(batch)
        return processed
