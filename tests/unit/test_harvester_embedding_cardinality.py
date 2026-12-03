from __future__ import annotations

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from chips.harvester.daemon import HarvesterDaemon
from chips.harvester.git_reader import CommitRecord
from chips.memory.models import MemoryRecord, MemoryType


def test_daemon_rejects_partial_embedding_batch_before_memory_persistence() -> None:
    connection = MagicMock()
    embedder = MagicMock()
    embedder.timeout_seconds = 1.0
    embedder.embed_batch.return_value = [[0.1, 0.2, 0.3]]
    extractor = MagicMock()
    extractor.extract.side_effect = [
        MemoryRecord(type=MemoryType.LESSON, scope="repo", content="first"),
        MemoryRecord(type=MemoryType.LESSON, scope="repo", content="second"),
    ]
    store = MagicMock()
    daemon = HarvesterDaemon(
        connection,
        embedder,
        repo_path=".",
        extractor=extractor,
        harvester_store=store,
    )
    commits = [
        CommitRecord("one", "A", "2026-09-12T00:00:00+00:00", "first", ["a.py"]),
        CommitRecord("two", "A", "2026-09-12T00:01:00+00:00", "second", ["b.py"]),
    ]

    with patch("chips.harvester.daemon.MemoryRepository") as repository_class:
        with pytest.raises(ValueError, match="expected 2 embeddings, received 1"):
            daemon._process_commits(commits, uuid4())

    repository_class.return_value.insert.assert_not_called()
    connection.commit.assert_not_called()
