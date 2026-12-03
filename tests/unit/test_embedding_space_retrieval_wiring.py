from unittest.mock import MagicMock, patch

from chips.compiler.builder import BriefBuilder
from chips.compiler.retrieval import retrieve_memories
from chips.harvester.embedding import E5HttpEmbedder, EmbeddingSpace
from chips.mcp.modules.memory import MemoryModule


def _space() -> EmbeddingSpace:
    return EmbeddingSpace(
        provider="e5",
        model="intfloat/multilingual-e5-base",
        version="1.0.0",
        dimensions=768,
        metric="cosine",
        normalized=True,
        query_prefix="query: ",
        document_prefix="passage: ",
    )


def _provider() -> E5HttpEmbedder:
    return E5HttpEmbedder("http://embedding.local", _space())


def test_retrieve_memories_passes_embedding_space_to_memory_tool() -> None:
    connection = MagicMock()
    embedding = [0.1] * 768

    with patch("chips.compiler.retrieval._search_memory", return_value=[]) as search:
        retrieve_memories(connection, embedding, embedding_space=_space().identity())

    search.assert_called_once_with(
        connection,
        embedding,
        scope=None,
        limit=5,
        tenant_id=None,
        embedding_space=_space().identity(),
    )


def test_memory_module_passes_provider_identity_to_semantic_search() -> None:
    connection = MagicMock()
    provider = _provider()
    provider.embed = MagicMock(return_value=[0.1] * 768)  # type: ignore[method-assign]
    module = MemoryModule(lambda: connection, provider)

    with patch("chips.mcp.modules.memory._search_memory", return_value=[]) as search:
        assert module.search_memory("find evidence") == []

    search.assert_called_once_with(
        connection,
        [0.1] * 768,
        scope=None,
        limit=10,
        tenant_id=None,
        embedding_space=_space().identity(),
    )


def test_brief_builder_passes_provider_identity_to_memory_retrieval() -> None:
    provider = _provider()
    builder = BriefBuilder(MagicMock(), provider, MagicMock())
    builder._runtime_probe_cache = (0.0, MagicMock())
    builder._workflow_probe_cache = (0.0, MagicMock())

    with (
        patch("chips.compiler.builder.BriefLearningService") as learning,
        patch("chips.compiler.builder.retrieve_memories", return_value=[]) as memories,
        patch("chips.compiler.builder.candidate_file_paths_from_memories", return_value=[]),
        patch("chips.compiler.builder.retrieve_file_signals", return_value=[]),
        patch("chips.compiler.builder.retrieve_diffs", return_value=[]),
    ):
        learning.return_value.load_adjustments.return_value = {}
        builder._retrieve([0.1] * 768, None, None, None)

    assert memories.call_args.kwargs["embedding_space"] == _space().identity()
