from unittest.mock import MagicMock, patch
from uuid import uuid4

from chips.harvester.daemon import HarvesterDaemon, _embedding_space_identity
from chips.harvester.embedding import E5HttpEmbedder, EmbeddingSpace, OllamaEmbedder
from chips.harvester.git_reader import CommitRecord
from chips.memory.models import MemoryRecord, MemoryType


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


def test_space_aware_embedder_exposes_its_canonical_provenance() -> None:
    provider = E5HttpEmbedder("http://embedding.local", _space())

    assert _embedding_space_identity(provider) == _space().identity()


def test_legacy_embedder_is_explicitly_unproven() -> None:
    provider = OllamaEmbedder("http://ollama.local", "nomic-embed-text")

    assert _embedding_space_identity(provider) is None


def test_daemon_persists_e5_identity_with_newly_harvested_memory() -> None:
    connection = MagicMock()
    embedder = MagicMock(spec=E5HttpEmbedder)
    embedder.embedding_space = _space()
    embedder.timeout_seconds = 1.0
    embedder.embed_batch.return_value = [[0.0, 1.0, 0.0]]
    extractor = MagicMock()
    record = MemoryRecord(
        type=MemoryType.LESSON,
        scope="compiler",
        content="Preserve the evidence contract.",
    )
    extractor.extract.return_value = record
    harvester_store = MagicMock()
    harvester_store.latest_ingested_sha.return_value = None
    daemon = HarvesterDaemon(
        connection,
        embedder,
        repo_path=".",
        extractor=extractor,
        harvester_store=harvester_store,
    )
    commit = CommitRecord(
        sha="abc123",
        author="Alice",
        committed_at="2026-09-12T00:00:00+00:00",
        message="Record embedding provenance",
        files_changed=["src/chips/harvester/embedding.py"],
    )

    with (
        patch("chips.harvester.daemon.GitIngestion") as ingestion_class,
        patch("chips.harvester.daemon.MemoryRepository") as repository_class,
    ):
        ingestion_class.return_value.ingest_commits.side_effect = lambda commits: list(commits)
        daemon._process_commits([commit], uuid4())

    assert record.embedding == [0.0, 1.0, 0.0]
    assert record.embedding_space == _space().identity()
    repository_class.return_value.insert.assert_called_once_with(record)
