"""Opt-in proof that a real E5 provider and daemon persist one tagged vector."""

from __future__ import annotations

import os
import shutil
import socket
import tempfile
from unittest.mock import MagicMock, patch

import git
import httpx
import pytest

from chips.harvester.daemon import HarvesterDaemon
from chips.harvester.embedding import E5HttpEmbedder, EmbeddingSpace
from chips.harvester.git_reader import CommitRecord
from chips.harvester.reembedding import MemoryReembedder
from chips.harvester.status_repository import HarvesterStatusRepository
from chips.memory.embedding_readiness import require_complete_embedding_space
from chips.memory.models import MemoryRecord, MemoryType
from chips.memory.repository import MemoryRepository


def _runtime_provider() -> E5HttpEmbedder:
    required = (
        "CHIPS_TEST_E5_BASE_URL",
        "CHIPS_TEST_E5_MODEL",
        "CHIPS_TEST_E5_VERSION",
        "CHIPS_TEST_E5_DIMENSIONS",
    )
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        pytest.skip(f"real E5 runtime proof is not configured: {', '.join(missing)}")
    try:
        dimensions = int(os.environ["CHIPS_TEST_E5_DIMENSIONS"])
    except ValueError as error:
        pytest.fail(f"CHIPS_TEST_E5_DIMENSIONS must be an integer: {error}")
    return E5HttpEmbedder(
        os.environ["CHIPS_TEST_E5_BASE_URL"],
        EmbeddingSpace(
            provider="e5",
            model=os.environ["CHIPS_TEST_E5_MODEL"],
            version=os.environ["CHIPS_TEST_E5_VERSION"],
            dimensions=dimensions,
            metric="cosine",
            normalized=True,
            query_prefix="query: ",
            document_prefix="passage: ",
        ),
        timeout=float(os.getenv("CHIPS_TEST_E5_TIMEOUT_SECONDS", "30")),
    )


def _closed_local_port() -> int:
    """Reserve then release an ephemeral loopback port for a native refusal."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def test_daemon_persists_real_e5_vector_with_canonical_space(conn, tmp_path) -> None:
    provider = _runtime_provider()
    commit = CommitRecord(
        sha="runtime-e5-commit",
        author="runtime-proof",
        committed_at="2026-09-12T00:00:00+00:00",
        message="exercise the external E5 provider",
        files_changed=["src/chips/harvester/daemon.py"],
    )
    extractor = MagicMock()
    extractor.extract.return_value = MemoryRecord(
        type=MemoryType.LESSON,
        scope="runtime-e5",
        content="The daemon must retain complete embedding provenance.",
        source=commit.sha,
    )
    daemon = HarvesterDaemon(
        conn,
        provider,
        repo_path=str(tmp_path),
        extractor=extractor,
    )

    with patch("chips.harvester.daemon.GitReader") as reader_class:
        reader_class.return_value.commits_since.return_value = [commit]
        assert daemon.run_once() == 1

    row = conn.execute(
        """
        SELECT embedding, embedding_space
        FROM cortex_memories
        WHERE source = %s
        """,
        (commit.sha,),
    ).fetchone()
    assert row is not None
    assert len(row[0]) == provider.embedding_space.dimensions
    assert row[1] == provider.embedding_space.identity()

    repository = MemoryRepository(conn)
    require_complete_embedding_space(
        repository.embedding_corpus_state(provider.embedding_space.identity())
    )
    retrieved = repository.semantic_search(
        provider.embed_query("embedding provenance for the harvester daemon"),
        limit=1,
        scope="runtime-e5",
        embedding_space=provider.embedding_space.identity(),
    )
    assert [record.source for record in retrieved] == [commit.sha]


def test_daemon_harvests_real_git_history_through_live_e5(conn) -> None:
    """Exercise the real reader, extractor, provider, and retrieval boundary."""
    provider = _runtime_provider()
    repo_path = tempfile.mkdtemp(prefix="chips_runtime_e5_")
    try:
        repo = git.Repo.init(repo_path)
        with repo.config_writer() as config:
            config.set_value("user", "name", "CHIPS Runtime Test")
            config.set_value("user", "email", "chips-runtime@example.test")
        source_file = os.path.join(repo_path, "auth.py")
        with open(source_file, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("def require_token(token: str) -> bool:\n    return bool(token)\n")
        repo.index.add(["auth.py"])
        commit = repo.index.commit("Fix token validation before protected action")

        daemon = HarvesterDaemon(conn, provider, repo_path=repo_path)
        assert daemon.run_once() == 1

        row = conn.execute(
            """
            SELECT embedding, embedding_space
            FROM cortex_memories
            WHERE source = %s
            """,
            (commit.hexsha,),
        ).fetchone()
        assert row is not None
        assert len(row[0]) == provider.embedding_space.dimensions
        assert row[1] == provider.embedding_space.identity()

        retrieved = MemoryRepository(conn).semantic_search(
            provider.embed_query("token validation before protected action"),
            limit=1,
            embedding_space=provider.embedding_space.identity(),
        )
        assert [record.source for record in retrieved] == [commit.hexsha]
    finally:
        shutil.rmtree(repo_path, ignore_errors=True)


def test_real_e5_reembedding_rebuilds_a_legacy_vector_to_completion(conn) -> None:
    """Prove the real batch endpoint can complete a resumable legacy-space rebuild."""
    provider = _runtime_provider()
    repository = MemoryRepository(conn)
    legacy_record = MemoryRecord(
        type=MemoryType.LESSON,
        scope="runtime-e5-reembed",
        content="Token validation must retain complete vector provenance.",
        source="runtime-e5-legacy-vector",
        embedding=[0.0] * provider.embedding_space.dimensions,
        embedding_space={
            "provider": "legacy",
            "model": "legacy-model",
            "version": "0",
            "dimensions": provider.embedding_space.dimensions,
            "metric": "cosine",
            "normalized": True,
            "query_prefix": "legacy-query: ",
            "document_prefix": "legacy-passage: ",
        },
    )
    legacy_id = repository.insert(legacy_record)
    conn.commit()

    assert MemoryReembedder(repository, provider).run(batch_size=1) == 1
    assert MemoryReembedder(repository, provider).run(batch_size=1) == 0
    require_complete_embedding_space(
        repository.embedding_corpus_state(provider.embedding_space.identity())
    )

    rebuilt = repository.get(legacy_id)
    assert rebuilt is not None
    assert rebuilt.embedding_space == provider.embedding_space.identity()
    assert rebuilt.embedding is not None
    assert len(rebuilt.embedding) == provider.embedding_space.dimensions
    retrieved = repository.semantic_search(
        provider.embed_query("token validation vector provenance"),
        limit=1,
        scope="runtime-e5-reembed",
        embedding_space=provider.embedding_space.identity(),
    )
    assert [record.id for record in retrieved] == [legacy_id]


def test_daemon_recovers_from_native_e5_transport_failure_then_live_e5(conn, tmp_path) -> None:
    """A real HTTP transport failure leaves no partial truth before a live retry."""
    provider = _runtime_provider()
    commit = CommitRecord(
        sha="runtime-e5-transport-retry",
        author="runtime-proof",
        committed_at="2026-09-12T00:00:00+00:00",
        message="recover the E5 transport boundary",
        files_changed=["src/chips/harvester/daemon.py"],
    )
    extractor = MagicMock()
    extractor.extract.return_value = MemoryRecord(
        type=MemoryType.LESSON,
        scope="runtime-e5-transport",
        content="Transport failures must not persist partial harvester truth.",
        source=commit.sha,
    )
    unavailable_provider = E5HttpEmbedder(
        f"http://127.0.0.1:{_closed_local_port()}",
        provider.embedding_space,
        timeout=0.5,
    )
    failed_daemon = HarvesterDaemon(
        conn,
        unavailable_provider,
        repo_path=str(tmp_path),
        extractor=extractor,
    )

    with patch("chips.harvester.daemon.GitReader") as reader_class:
        reader_class.return_value.commits_since.return_value = [commit]
        with pytest.raises(httpx.TransportError):
            failed_daemon.run_once()

    assert conn.execute(
        "SELECT count(*) FROM cortex_git_commits WHERE sha = %s", (commit.sha,)
    ).fetchone()[0] == 0
    assert conn.execute(
        "SELECT count(*) FROM cortex_memories WHERE source = %s", (commit.sha,)
    ).fetchone()[0] == 0
    failed_status = HarvesterStatusRepository(conn).get()
    assert failed_status is not None
    assert failed_status.last_run_result == "failed"
    assert failed_status.active_run_id is None
    assert failed_status.consecutive_failures == 1

    retry_daemon = HarvesterDaemon(
        conn,
        provider,
        repo_path=str(tmp_path),
        extractor=extractor,
    )
    with patch("chips.harvester.daemon.GitReader") as reader_class:
        reader_class.return_value.commits_since.return_value = [commit]
        assert retry_daemon.run_once() == 1

    assert conn.execute(
        "SELECT count(*) FROM cortex_git_commits WHERE sha = %s", (commit.sha,)
    ).fetchone()[0] == 1
    assert conn.execute(
        "SELECT count(*) FROM cortex_memories WHERE source = %s", (commit.sha,)
    ).fetchone()[0] == 1
    recovered_status = HarvesterStatusRepository(conn).get()
    assert recovered_status is not None
    assert recovered_status.last_run_result == "succeeded"
    assert recovered_status.active_run_id is None
    assert recovered_status.consecutive_failures == 0
