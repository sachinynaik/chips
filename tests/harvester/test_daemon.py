from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from chips.harvester.daemon import HarvesterDaemon
from chips.harvester.git_reader import CommitRecord


def _fake_commit(sha: str = "abc123", message: str = "fix crash") -> CommitRecord:
    return CommitRecord(
        sha=sha,
        author="Alice",
        committed_at="2026-05-13T10:00:00+00:00",
        message=message,
        files_changed=["src/auth/login.py"],
    )


def _make_embedder(vector: list[float] | None = None) -> MagicMock:
    m = MagicMock()
    v = vector or [0.1] * 768
    m.embed.return_value = v
    m.embed_batch.side_effect = lambda texts: [v for _ in texts]
    return m


@pytest.fixture(autouse=True)
def _reset_singleton_harvester_status(conn):
    """Keep daemon tests independent despite the singleton status row."""
    conn.execute("TRUNCATE cortex_harvester_status")
    conn.commit()


def test_run_once_returns_zero_when_no_new_commits(conn):
    with patch("chips.harvester.daemon.GitReader") as mock_reader_cls:
        mock_reader_cls.return_value.commits_since.return_value = []
        daemon = HarvesterDaemon(conn, _make_embedder(), repo_path=".")
        count = daemon.run_once()
    assert count == 0


def test_run_once_ingests_commits_to_db(conn):
    commits = [_fake_commit("sha1", "fix login crash")]
    with patch("chips.harvester.daemon.GitReader") as mock_reader_cls:
        mock_reader_cls.return_value.commits_since.return_value = commits
        daemon = HarvesterDaemon(conn, _make_embedder(), repo_path=".")
        daemon.run_once()
    row = conn.execute(
        "SELECT sha FROM cortex_git_commits WHERE sha = 'sha1'"
    ).fetchone()
    assert row is not None


def test_run_once_writes_memory_for_each_commit(conn):
    commits = [
        _fake_commit("sha1", "fix auth crash"),
        _fake_commit("sha2", "add retry logic"),
    ]
    with patch("chips.harvester.daemon.GitReader") as mock_reader_cls:
        mock_reader_cls.return_value.commits_since.return_value = commits
        daemon = HarvesterDaemon(conn, _make_embedder(), repo_path=".")
        count = daemon.run_once()
    assert count == 2


def test_run_once_skips_merge_commits(conn):
    commits = [
        _fake_commit("sha1", "Merge branch 'main' into feature"),
        _fake_commit("sha2", "fix real bug"),
    ]
    with patch("chips.harvester.daemon.GitReader") as mock_reader_cls:
        mock_reader_cls.return_value.commits_since.return_value = commits
        daemon = HarvesterDaemon(conn, _make_embedder(), repo_path=".")
        count = daemon.run_once()
    assert count == 1


def test_run_once_embeds_memory_content(conn):
    commits = [_fake_commit("sha1", "fix crash")]
    embedder = _make_embedder()
    with patch("chips.harvester.daemon.GitReader") as mock_reader_cls:
        mock_reader_cls.return_value.commits_since.return_value = commits
        daemon = HarvesterDaemon(conn, embedder, repo_path=".")
        daemon.run_once()
    embedder.embed_batch.assert_called_once_with(["fix crash"])
    embedder.embed.assert_not_called()


def test_run_once_passes_since_sha_to_reader(conn):
    # Pre-insert a commit so the daemon knows the last SHA
    conn.execute(
        """
        INSERT INTO cortex_git_commits (sha, author, committed_at, message, files_changed)
        VALUES ('prev_sha', 'Alice', now(), 'previous commit', '{}')
        """
    )
    conn.commit()

    with patch("chips.harvester.daemon.GitReader") as mock_reader_cls:
        mock_reader_cls.return_value.commits_since.return_value = []
        daemon = HarvesterDaemon(conn, _make_embedder(), repo_path=".")
        daemon.run_once()
        mock_reader_cls.return_value.commits_since.assert_called_once()
        call_kwargs = mock_reader_cls.return_value.commits_since.call_args
        assert call_kwargs[1].get("since_sha") == "prev_sha" or call_kwargs[0][0] == "prev_sha"


def test_run_once_memory_stored_in_db(conn):
    commits = [_fake_commit("sha99", "refactor auth module")]
    with patch("chips.harvester.daemon.GitReader") as mock_reader_cls:
        mock_reader_cls.return_value.commits_since.return_value = commits
        daemon = HarvesterDaemon(conn, _make_embedder(), repo_path=".")
        daemon.run_once()
    row = conn.execute(
        "SELECT content, scope FROM cortex_memories WHERE source = 'sha99'"
    ).fetchone()
    assert row is not None
    assert row[0] == "refactor auth module"
    assert row[1] == "auth"


def test_a_commit_the_cursor_reads_again_gets_no_second_memory(conn):
    # The cursor is the ingested commit with the latest author date. A rebased or
    # cherry-picked commit keeps its old author date, so HEAD is older than its
    # parent and every later run re-reads it. Its memory must be written once.
    import shutil
    import tempfile
    from pathlib import Path

    import git

    path = Path(tempfile.mkdtemp(prefix="chips_daemon_reread_"))  # container-local: see test_git_reader
    try:
        repo = git.Repo.init(path)
        with repo.config_writer() as cw:
            cw.set_value("user", "name", "Tester")
            cw.set_value("user", "email", "tester@example.invalid")
        shas = []
        for name, message, day in (("a.txt", "fix crash in login", 2), ("b.txt", "fix retry in sync", 1)):
            (path / name).write_text(f"{message}\n")
            repo.index.add([name])
            stamp = f"{1_767_268_800 + day * 86_400} +0000"
            shas.append(repo.index.commit(message, author_date=stamp, commit_date=stamp).hexsha)

        daemon = HarvesterDaemon(conn, _make_embedder(), repo_path=str(path))
        assert daemon.run_once() == 2
        assert daemon.run_once() == 0  # HEAD is read again, and nothing is written for it

        rows = conn.execute(
            "SELECT source, count(*) FROM cortex_memories WHERE source = ANY(%s) GROUP BY source",
            (shas,),
        ).fetchall()
        assert sorted(rows) == sorted((sha, 1) for sha in shas)
    finally:
        shutil.rmtree(path, ignore_errors=True)
