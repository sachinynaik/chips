from __future__ import annotations

import pytest

from chips.memory.embedding_readiness import (
    EmbeddingCorpusState,
    EmbeddingSpaceNotReadyError,
    require_complete_embedding_space,
)


def test_empty_memory_corpus_is_ready_for_a_new_embedding_space() -> None:
    require_complete_embedding_space(EmbeddingCorpusState(active_records=0, matching_records=0))


def test_fully_reembedded_memory_corpus_is_ready() -> None:
    require_complete_embedding_space(EmbeddingCorpusState(active_records=3, matching_records=3))


def test_mixed_embedding_corpus_fails_closed_until_reembedding_completes() -> None:
    with pytest.raises(EmbeddingSpaceNotReadyError, match="2 active memory records"):
        require_complete_embedding_space(EmbeddingCorpusState(active_records=3, matching_records=1))
