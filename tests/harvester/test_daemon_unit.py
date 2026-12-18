from __future__ import annotations

from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest

from chips.harvester.daemon import HarvesterDaemon
from chips.harvester.embedding import E5HttpEmbedder, EmbeddingSpace, OllamaEmbedder
from chips.harvester.extractor import CommitMemoryExtractor
from chips.harvester.git_reader import CommitRecord


def _commit(**kwargs) -> CommitRecord:
    defaults = dict(
        sha="abc123",
        author="Alice",
        committed_at="2026-05-01T00:00:00+00:00",
        message="fix bug",
        files_changed=["src/auth.py"],
    )
    defaults.update(kwargs)
    return CommitRecord(**defaults)


def _conn() -> MagicMock:
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = ("owned",)
    return conn


def _embedder() -> MagicMock:
    m = MagicMock(spec=OllamaEmbedder)
    m.embed.return_value = [0.1] * 768
    m.embed_batch.side_effect = lambda texts: [[0.1] * 768 for _ in texts]
    return m


def _daemon(extractor=None, **kwargs) -> HarvesterDaemon:
    harvester_store = kwargs.pop("harvester_store", MagicMock())
    harvester_store.latest_ingested_sha.return_value = None
    return HarvesterDaemon(
        conn=_conn(),
        embedder=_embedder(),
        repo_path=".",
        extractor=extractor,
        harvester_store=harvester_store,
        **kwargs,
    )


def _all_new_ingestion():
    """Patch GitIngestion so every commit it is given is new to truth (ingest_commits returns them all)."""
    ingestion = MagicMock()
    ingestion.return_value.ingest_commits.side_effect = lambda commits: list(commits)
    return patch("chips.harvester.daemon.GitIngestion", ingestion)


def _run_with_commits(daemon: HarvesterDaemon, commits: list[CommitRecord]) -> int:
    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        with _all_new_ingestion():
            with patch("chips.harvester.daemon.MemoryRepository"):
                mock_reader.return_value.commits_since.return_value = commits
                return daemon.run_once()


# ── Extractor wiring ──────────────────────────────────────────────────────────

def test_daemon_uses_default_extractor_when_none_provided():
    daemon = _daemon()
    assert isinstance(daemon._extractor, CommitMemoryExtractor)


def test_daemon_rejects_embedding_timeout_that_can_expire_active_lease():
    embedder = _embedder()
    embedder.timeout_seconds = 300.0

    with pytest.raises(ValueError, match="embedding timeout must be below active lease timeout"):
        HarvesterDaemon(
            conn=_conn(),
            embedder=embedder,
            repo_path=".",
            active_lease_timeout_seconds=300.0,
        )


def _e5_embedder(timeout: float) -> E5HttpEmbedder:
    return E5HttpEmbedder(
        "http://e5.invalid",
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
        timeout=timeout,
    )


def test_e5_embedder_reports_how_many_texts_one_request_carries():
    assert _e5_embedder(30.0).max_texts_per_request == 32


def test_daemon_bounds_a_whole_embed_batch_not_one_request_against_the_lease():
    # H8: the daemon refreshes its lease once per 64-record chunk; E5 splits that
    # chunk into two 32-text requests, each allowed the full timeout. 2 x 200s
    # can outlive a 300s lease even though one request (200s) cannot.
    with pytest.raises(ValueError, match="2 requests of up to 200"):
        HarvesterDaemon(
            conn=_conn(),
            embedder=_e5_embedder(200.0),
            repo_path=".",
            active_lease_timeout_seconds=300.0,
        )


def test_daemon_accepts_an_embed_batch_that_fits_inside_the_lease():
    HarvesterDaemon(
        conn=_conn(),
        embedder=_e5_embedder(140.0),
        repo_path=".",
        active_lease_timeout_seconds=300.0,
        harvester_store=MagicMock(),
    )


@pytest.mark.parametrize("lease_timeout", [0.0, float("inf")])
def test_daemon_rejects_nonpositive_or_nonfinite_active_lease_timeout(lease_timeout):
    with pytest.raises(ValueError, match="positive finite"):
        HarvesterDaemon(
            conn=_conn(),
            embedder=_embedder(),
            repo_path=".",
            active_lease_timeout_seconds=lease_timeout,
        )


def test_daemon_uses_provided_extractor():
    extractor = MagicMock(spec=CommitMemoryExtractor)
    daemon = _daemon(extractor=extractor)
    assert daemon._extractor is extractor


def test_daemon_calls_provided_extractor_for_each_commit():
    extractor = MagicMock(spec=CommitMemoryExtractor)
    record = MagicMock()
    record.content = "enriched lesson"
    record.embedding = None
    extractor.extract.return_value = record

    commits = [_commit(sha="s1"), _commit(sha="s2")]
    daemon = _daemon(extractor=extractor)
    _run_with_commits(daemon, commits)

    assert extractor.extract.call_count == 2


def test_daemon_embeds_content_from_provided_extractor():
    extractor = MagicMock(spec=CommitMemoryExtractor)
    record = MagicMock()
    record.content = "enriched lesson from pyrefly + semgrep"
    record.embedding = None
    extractor.extract.return_value = record

    daemon = _daemon(extractor=extractor)
    _run_with_commits(daemon, [_commit()])

    daemon._embedder.embed_batch.assert_called_once_with(
        ["enriched lesson from pyrefly + semgrep"]
    )
    daemon._embedder.embed.assert_not_called()


def test_daemon_skips_none_records_from_provided_extractor():
    extractor = MagicMock(spec=CommitMemoryExtractor)
    extractor.extract.return_value = None

    daemon = _daemon(extractor=extractor)
    count = _run_with_commits(daemon, [_commit(message="Merge branch 'main'")])

    assert count == 0


def test_daemon_returns_correct_count_with_mixed_extractions():
    extractor = MagicMock(spec=CommitMemoryExtractor)
    record = MagicMock()
    record.content = "lesson"
    record.embedding = None
    extractor.extract.side_effect = [record, None, record]

    daemon = _daemon(extractor=extractor)
    count = _run_with_commits(daemon, [_commit(sha=f"s{i}") for i in range(3)])

    assert count == 2


# ── Batched embedding (perf: avoid one HTTP round-trip per commit) ────────────

def test_daemon_embeds_all_records_in_one_batch_call_not_per_commit():
    extractor = MagicMock(spec=CommitMemoryExtractor)
    records = []
    for i in range(3):
        record = MagicMock()
        record.content = f"lesson {i}"
        record.embedding = None
        records.append(record)
    extractor.extract.side_effect = records

    daemon = _daemon(extractor=extractor)
    commits = [_commit(sha=f"s{i}") for i in range(3)]
    _run_with_commits(daemon, commits)

    daemon._embedder.embed_batch.assert_called_once_with(
        ["lesson 0", "lesson 1", "lesson 2"]
    )
    daemon._embedder.embed.assert_not_called()


def test_daemon_assigns_correct_embedding_per_record_from_batch():
    extractor = MagicMock(spec=CommitMemoryExtractor)
    records = []
    for i in range(3):
        record = MagicMock()
        record.content = f"lesson {i}"
        record.embedding = None
        records.append(record)
    extractor.extract.side_effect = records

    embedder = MagicMock(spec=OllamaEmbedder)
    vectors = [[float(i)] * 4 for i in range(3)]
    embedder.embed_batch.return_value = vectors

    daemon = HarvesterDaemon(
        conn=_conn(), embedder=embedder, repo_path=".", extractor=extractor
    )
    commits = [_commit(sha=f"s{i}") for i in range(3)]
    _run_with_commits(daemon, commits)

    for record, expected in zip(records, vectors):
        assert record.embedding == expected


def test_daemon_skips_none_records_before_batching_and_still_embeds_rest():
    extractor = MagicMock(spec=CommitMemoryExtractor)
    kept = MagicMock()
    kept.content = "kept lesson"
    kept.embedding = None
    extractor.extract.side_effect = [None, kept]

    daemon = _daemon(extractor=extractor)
    count = _run_with_commits(daemon, [_commit(sha="s0"), _commit(sha="s1")])

    assert count == 1
    daemon._embedder.embed_batch.assert_called_once_with(["kept lesson"])


# ── Backward compatibility ────────────────────────────────────────────────────

def test_daemon_default_extractor_extracts_commit_message():
    daemon = _daemon()
    commits = [_commit(message="fix auth crash", sha="sha_unit")]
    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        with _all_new_ingestion():
            with patch("chips.harvester.daemon.MemoryRepository"):
                mock_reader.return_value.commits_since.return_value = commits
                daemon.run_once()
    daemon._embedder.embed_batch.assert_called_once_with(["fix auth crash"])
    daemon._embedder.embed.assert_not_called()


# ── Backfill limit ────────────────────────────────────────────────────────────
# run_once() previously hardcoded GitReader.commits_since()'s default limit=100,
# so a repo with >100 commits could never be fully backfilled: the first cycle
# only ever sees the newest 100 commits, and _last_ingested_sha() then jumps
# straight to HEAD, permanently skipping everything older.

def test_daemon_run_once_defaults_limit_to_100():
    daemon = _daemon()
    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        with _all_new_ingestion():
            with patch("chips.harvester.daemon.MemoryRepository"):
                mock_reader.return_value.commits_since.return_value = []
                daemon.run_once()
    head = mock_reader.return_value.head_sha.return_value
    mock_reader.return_value.commits_since.assert_called_once_with(
        since_sha=None, limit=100, until_sha=head, offset=0,
        known=daemon._harvester_store.ingested_shas_among,
    )


def test_daemon_run_once_passes_explicit_limit_through_for_backfill():
    daemon = _daemon()
    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        with _all_new_ingestion():
            with patch("chips.harvester.daemon.MemoryRepository"):
                mock_reader.return_value.commits_since.return_value = []
                daemon.run_once(limit=100_000)
    head = mock_reader.return_value.head_sha.return_value
    mock_reader.return_value.commits_since.assert_called_once_with(
        since_sha=None, limit=100_000, until_sha=head, offset=0,
        known=daemon._harvester_store.ingested_shas_among,
    )


# P2: a backlog larger than `limit` used to lose everything but the newest page.
# One run now pages through every pending commit of the range pinned at its start.

def test_daemon_run_once_ingests_a_backlog_larger_than_the_limit_in_one_run():
    status_repo = MagicMock()
    run_id = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    status_repo.mark_started.return_value = run_id
    daemon = _daemon(status_repository=status_repo)
    daemon._harvester_store.latest_ingested_sha.return_value = "c" * 40
    backlog = [_commit(sha=f"{i:040x}", message=f"fix {i}") for i in range(7)]
    pages = {0: backlog[0:3], 3: backlog[3:6], 6: backlog[6:7]}

    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        reader = mock_reader.return_value
        reader.head_sha.return_value = "d" * 40
        reader.commits_since.side_effect = lambda **kw: pages[kw["offset"]]
        with _all_new_ingestion() as ingestion:
            with patch("chips.harvester.daemon.MemoryRepository"):
                count = daemon.run_once(limit=3)

    assert count == 7
    assert [c.kwargs for c in reader.commits_since.call_args_list] == [
        {
            "since_sha": "c" * 40, "limit": 3, "until_sha": "d" * 40, "offset": offset,
            "known": daemon._harvester_store.ingested_shas_among,
        }
        for offset in (0, 3, 6)
    ]
    ingested = [c.args[0] for c in ingestion.return_value.ingest_commits.call_args_list]
    assert ingested == [backlog[0:3], backlog[3:6], backlog[6:7]]
    status_repo.mark_succeeded.assert_called_once_with(run_id, poll_interval_seconds=60)
    status_repo.mark_failed.assert_not_called()


def test_daemon_run_once_finishes_on_an_empty_page_after_an_exact_multiple():
    status_repo = MagicMock()
    status_repo.mark_started.return_value = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
    daemon = _daemon(status_repository=status_repo)
    backlog = [_commit(sha=f"{i:040x}") for i in range(4)]
    pages = {0: backlog[0:2], 2: backlog[2:4], 4: []}

    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        mock_reader.return_value.commits_since.side_effect = lambda **kw: pages[kw["offset"]]
        with _all_new_ingestion():
            with patch("chips.harvester.daemon.MemoryRepository"):
                assert daemon.run_once(limit=2) == 4

    status_repo.mark_succeeded.assert_called_once()


def test_daemon_run_once_refuses_a_limit_below_one_before_starting_a_run():
    status_repo = MagicMock()
    daemon = _daemon(status_repository=status_repo)
    with pytest.raises(ValueError, match="limit"):
        daemon.run_once(limit=0)
    status_repo.mark_started.assert_not_called()


def test_daemon_marks_started_and_succeeded_even_when_no_new_commits():
    status_repo = MagicMock()
    heartbeat_repo = MagicMock()
    run_id = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    status_repo.mark_started.return_value = run_id
    daemon = _daemon(
        status_repository=status_repo,
        heartbeat_status_repository=heartbeat_repo,
    )

    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        with _all_new_ingestion():
            with patch("chips.harvester.daemon.MemoryRepository"):
                mock_reader.return_value.commits_since.return_value = []
                assert daemon.run_once() == 0

    status_repo.mark_started.assert_called_once_with(poll_interval_seconds=60)
    status_repo.mark_succeeded.assert_called_once_with(run_id, poll_interval_seconds=60)
    status_repo.mark_failed.assert_not_called()
    heartbeat_repo.heartbeat.assert_called_once_with(run_id)
    status_repo.heartbeat.assert_not_called()


def test_daemon_marks_failed_when_run_once_raises():
    conn = _conn()
    status_repo = MagicMock()
    heartbeat_repo = MagicMock()
    run_id = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    status_repo.mark_started.return_value = run_id
    daemon = HarvesterDaemon(
        conn=conn,
        embedder=_embedder(),
        repo_path=".",
        status_repository=status_repo,
        heartbeat_status_repository=heartbeat_repo,
    )

    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        mock_reader.return_value.commits_since.side_effect = RuntimeError("boom")
        try:
            daemon.run_once()
            assert False, "expected RuntimeError"
        except RuntimeError as exc:
            assert str(exc) == "boom"

    status_repo.mark_started.assert_called_once_with(poll_interval_seconds=60)
    status_repo.mark_succeeded.assert_not_called()
    status_repo.mark_failed.assert_called_once_with(
        "boom", run_id, poll_interval_seconds=60
    )
    conn.rollback.assert_called_once_with()


def test_daemon_rolls_back_and_marks_failed_when_extraction_is_interrupted():
    conn = _conn()
    status_repo = MagicMock()
    heartbeat_repo = MagicMock()
    run_id = UUID("abababab-abab-abab-abab-abababababab")
    status_repo.mark_started.return_value = run_id
    extractor = MagicMock(spec=CommitMemoryExtractor)
    extractor.extract.side_effect = RuntimeError("extraction interrupted")
    daemon = HarvesterDaemon(
        conn=conn,
        embedder=_embedder(),
        repo_path=".",
        extractor=extractor,
        status_repository=status_repo,
        heartbeat_status_repository=heartbeat_repo,
    )

    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        with _all_new_ingestion() as mock_ingestion:
            with patch("chips.harvester.daemon.MemoryRepository"):
                mock_reader.return_value.commits_since.return_value = [_commit()]
                with pytest.raises(RuntimeError, match="extraction interrupted"):
                    daemon.run_once()

    mock_ingestion.return_value.ingest_commits.assert_called_once_with([_commit()])
    conn.rollback.assert_called_once_with()
    status_repo.mark_failed.assert_called_once_with(
        "extraction interrupted", run_id, poll_interval_seconds=60
    )
    status_repo.mark_succeeded.assert_not_called()


def test_daemon_raises_when_a_dedicated_heartbeat_loses_the_lease():
    status_repo = MagicMock()
    heartbeat_repo = MagicMock()
    run_id = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
    status_repo.mark_started.return_value = run_id
    heartbeat_repo.heartbeat.return_value = False
    daemon = _daemon(
        status_repository=status_repo,
        heartbeat_status_repository=heartbeat_repo,
    )

    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        mock_reader.return_value.commits_since.return_value = []
        try:
            daemon.run_once()
            assert False, "expected lost lease error"
        except RuntimeError as exc:
            assert str(exc) == "harvester lease was lost"

    status_repo.mark_failed.assert_called_once_with(
        "harvester lease was lost", run_id, poll_interval_seconds=60
    )


def test_daemon_replay_range_acquires_replay_lease_and_uses_fixed_bounds():
    status_repo = MagicMock()
    heartbeat_repo = MagicMock()
    run_id = UUID("dddddddd-dddd-dddd-dddd-dddddddddddd")
    daemon = _daemon(
        status_repository=status_repo,
        heartbeat_status_repository=heartbeat_repo,
    )

    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        mock_reader.return_value.commits_between.return_value = []
        assert (
            daemon.replay_range(
                start_exclusive_sha="base-sha",
                end_inclusive_sha="target-sha",
                limit=25,
                run_id=run_id,
            )
            == 0
        )

    mock_reader.return_value.commits_between.assert_called_once_with(
        start_exclusive_sha="base-sha",
        end_inclusive_sha="target-sha",
        limit=25,
        offset=0,
    )
    status_repo.mark_started.assert_not_called()
    status_repo.mark_replaying.assert_not_called()
    status_repo.mark_succeeded.assert_called_once_with(run_id, poll_interval_seconds=60)
    heartbeat_repo.heartbeat.assert_called_once_with(run_id)


def test_controller_owned_replay_does_not_terminalize_status_before_checkpoint():
    status_repo = MagicMock()
    heartbeat_repo = MagicMock()
    run_id = UUID("efefefef-efef-efef-efef-efefefefefef")
    daemon = _daemon(
        status_repository=status_repo,
        heartbeat_status_repository=heartbeat_repo,
    )

    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        mock_reader.return_value.commits_between.return_value = []
        assert daemon.replay_range(
            start_exclusive_sha="base-sha",
            end_inclusive_sha="target-sha",
            limit=25,
            run_id=run_id,
            finalize_status=False,
        ) == 0

    status_repo.mark_succeeded.assert_not_called()
    heartbeat_repo.heartbeat.assert_called_once_with(run_id)


def test_controller_owned_replay_failure_leaves_the_lease_for_the_controller():
    """H1: a replay the controller owns must not be marked failed by the daemon.

    The controller blocks the lease for manual resume; marking it failed first
    makes that block miss and lets recover() auto-replay again.
    """
    status_repo = MagicMock()
    run_id = UUID("abababab-abab-abab-abab-abababababab")
    daemon = _daemon(status_repository=status_repo, heartbeat_status_repository=MagicMock())

    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        mock_reader.return_value.commits_between.side_effect = ValueError("bad revision")
        with pytest.raises(ValueError, match="bad revision"):
            daemon.replay_range(
                start_exclusive_sha="base-sha", end_inclusive_sha="target-sha",
                limit=25, run_id=run_id, finalize_status=False,
            )

    status_repo.mark_failed.assert_not_called()


def test_operator_replay_failure_still_marks_the_run_failed():
    status_repo = MagicMock()
    run_id = UUID("acacacac-acac-acac-acac-acacacacacac")
    daemon = _daemon(status_repository=status_repo, heartbeat_status_repository=MagicMock())

    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        mock_reader.return_value.commits_between.side_effect = ValueError("bad revision")
        with pytest.raises(ValueError):
            daemon.replay_range(
                start_exclusive_sha="base-sha", end_inclusive_sha="target-sha",
                limit=25, run_id=run_id,
            )

    status_repo.mark_failed.assert_called_once()


# ── A commit already in truth is not written again ────────────────────────────

def _ingestion_reporting_new(new_shas):
    ingestion = MagicMock()
    ingestion.return_value.ingest_commits.side_effect = lambda commits: [
        c for c in commits if c.sha in new_shas
    ]
    return patch("chips.harvester.daemon.GitIngestion", ingestion)


def test_run_once_writes_memories_only_for_commits_new_to_truth():
    # The cursor can re-read a commit already ingested (a rebased HEAD keeps an
    # old author date). Its memory was written with its truth row, in the same
    # transaction, so writing it again duplicates it.
    extractor = MagicMock(spec=CommitMemoryExtractor)
    extractor.extract.side_effect = lambda commit: MagicMock(content=commit.sha, embedding=None)
    daemon = _daemon(extractor=extractor)
    with patch("chips.harvester.daemon.GitReader") as reader:
        reader.return_value.commits_since.return_value = [_commit(sha="old"), _commit(sha="new")]
        with _ingestion_reporting_new({"new"}):
            with patch("chips.harvester.daemon.MemoryRepository") as repository:
                assert daemon.run_once() == 1

    assert [c.args[0].sha for c in extractor.extract.call_args_list] == ["new"]
    assert repository.return_value.insert.call_count == 1


def test_replay_of_an_ingested_range_writes_no_memory():
    extractor = MagicMock(spec=CommitMemoryExtractor)
    daemon = _daemon(extractor=extractor)
    with patch("chips.harvester.daemon.GitReader") as reader:
        reader.return_value.commits_between.return_value = [_commit(sha="a"), _commit(sha="b")]
        with _ingestion_reporting_new(set()):
            with patch("chips.harvester.daemon.MemoryRepository") as repository:
                assert (
                    daemon.replay_range(
                        start_exclusive_sha="base-sha",
                        end_inclusive_sha="target-sha",
                        limit=25,
                        run_id=UUID("abababab-abab-abab-abab-abababababab"),
                    )
                    == 0
                )

    extractor.extract.assert_not_called()
    repository.return_value.insert.assert_not_called()

@pytest.mark.parametrize("finalize_status", [True, False], ids=["operator", "controller"])
def test_replay_range_replays_a_range_larger_than_the_limit(finalize_status):
    # M1: replay read one newest-first page of `limit` commits, so the oldest
    # commits of a longer approved range were never ingested and nothing said so.
    status_repo = MagicMock()
    run_id = UUID("abababab-abab-abab-abab-abababababab")
    daemon = _daemon(status_repository=status_repo)
    span = [_commit(sha=f"{i:040x}", message=f"replay {i}") for i in range(7)]
    pages = {0: span[0:3], 3: span[3:6], 6: span[6:7]}

    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        reader = mock_reader.return_value
        reader.commits_between.side_effect = lambda **kw: pages[kw["offset"]]
        with _all_new_ingestion() as ingestion:
            with patch("chips.harvester.daemon.MemoryRepository"):
                count = daemon.replay_range(
                    start_exclusive_sha="a" * 40,
                    end_inclusive_sha="b" * 40,
                    limit=3,
                    run_id=run_id,
                    finalize_status=finalize_status,
                )

    assert count == 7
    assert [c.kwargs["offset"] for c in reader.commits_between.call_args_list] == [0, 3, 6]
    ingested = [c.args[0] for c in ingestion.return_value.ingest_commits.call_args_list]
    assert ingested == [span[0:3], span[3:6], span[6:7]]
    assert status_repo.mark_succeeded.call_count == (1 if finalize_status else 0)
    status_repo.mark_failed.assert_not_called()

# ── R1: a polling run reads a bounded number of pages; the next poll continues ──


def test_run_once_stops_after_max_pages_and_marks_the_run_succeeded():
    status_repo = MagicMock()
    run_id = UUID("cdcdcdcd-cdcd-cdcd-cdcd-cdcdcdcdcdcd")
    status_repo.mark_started.return_value = run_id
    daemon = _daemon(status_repository=status_repo)
    backlog = [_commit(sha=f"{i:040x}") for i in range(7)]
    pages = {0: backlog[0:3], 3: backlog[3:6], 6: backlog[6:7]}

    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        reader = mock_reader.return_value
        reader.commits_since.side_effect = lambda **kw: pages[kw["offset"]]
        reader.pending_count.return_value = len(backlog)
        with _all_new_ingestion() as ingestion:
            with patch("chips.harvester.daemon.MemoryRepository"):
                count = daemon.run_once(limit=3, max_pages=2)

    assert count == 6
    assert daemon.pending_after_run == 1
    assert [c.kwargs["offset"] for c in reader.commits_since.call_args_list] == [0, 3]
    ingested = [c.args[0] for c in ingestion.return_value.ingest_commits.call_args_list]
    assert ingested == [backlog[0:3], backlog[3:6]]
    status_repo.mark_succeeded.assert_called_once_with(run_id, poll_interval_seconds=60)


@pytest.mark.parametrize("max_pages", [0, -1])
def test_run_once_refuses_a_page_cap_below_one_before_starting_a_run(max_pages):
    status_repo = MagicMock()
    daemon = _daemon(status_repository=status_repo)
    with pytest.raises(ValueError, match="page cap"):
        daemon.run_once(max_pages=max_pages)
    status_repo.mark_started.assert_not_called()


def test_the_polling_loop_caps_the_pages_of_each_run():
    # R1: an uncapped polling run on a large backlog held the lease for hours and
    # reported "running" the whole time.
    daemon = _daemon(max_pages_per_run=4)
    with patch.object(daemon, "run_once", return_value=0) as run_once:
        with patch("chips.harvester.daemon.time.sleep", side_effect=KeyboardInterrupt):
            with pytest.raises(KeyboardInterrupt):
                daemon.run()
    run_once.assert_called_once_with(max_pages=4)


@pytest.mark.parametrize("max_pages_per_run", [0, -3])
def test_daemon_refuses_a_page_cap_below_one(max_pages_per_run):
    with pytest.raises(ValueError, match="page cap"):
        _daemon(max_pages_per_run=max_pages_per_run)


# ── R10: already-ingested commits never use up a capped run ──────────────────


def _truth_store(truth: dict[str, str]) -> MagicMock:
    """A store whose cursor is the date-latest commit in ``truth`` (sha -> ISO date)."""
    from datetime import datetime

    store = MagicMock()
    store.latest_ingested_sha.side_effect = lambda: (
        max(truth, key=lambda sha: datetime.fromisoformat(truth[sha])) if truth else None
    )
    store.ingested_shas_among.side_effect = lambda shas: {sha for sha in shas if sha in truth}
    return store


def test_capped_runs_reach_head_past_a_future_dated_commit():
    # R10 (apply-sop-builder): the cursor is the date-latest ingested commit. A
    # future-dated commit early in history makes every later run list again the
    # commits it already ingested after it; with the page cap those re-reads used
    # up every page, so no run ingested anything new and each reported success.
    import shutil
    import tempfile
    from pathlib import Path

    import git

    path = Path(tempfile.mkdtemp(prefix="chips_daemon_r10_"))
    try:
        repo = git.Repo.init(path)
        with repo.config_writer() as cw:
            cw.set_value("user", "name", "Tester")
            cw.set_value("user", "email", "tester@example.invalid")
        shas = []
        for index, day in enumerate((1, 100, 2, 3, 4)):  # the second commit is future-dated
            (path / f"f{index}.txt").write_text(f"{index}\n")
            repo.index.add([f"f{index}.txt"])
            stamp = f"{1_767_268_800 + day * 86_400} +0000"
            shas.append(repo.index.commit(f"fix {index}", author_date=stamp, commit_date=stamp).hexsha)

        truth: dict[str, str] = {}

        def ingest(commits):
            new = [commit for commit in commits if commit.sha not in truth]
            truth.update({commit.sha: commit.committed_at for commit in new})
            return new

        daemon = HarvesterDaemon(
            conn=_conn(),
            embedder=_embedder(),
            repo_path=str(path),
            harvester_store=_truth_store(truth),
        )
        with patch("chips.harvester.daemon.GitIngestion") as ingestion:
            ingestion.return_value.ingest_commits.side_effect = ingest
            with patch("chips.harvester.daemon.MemoryRepository"):
                for _ in shas:
                    daemon.run_once(limit=1, max_pages=1)

        assert sorted(truth) == sorted(shas)
    finally:
        shutil.rmtree(path, ignore_errors=True)


def test_run_once_asks_the_store_which_listed_commits_are_already_in_truth():
    daemon = _daemon()
    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        mock_reader.return_value.commits_since.return_value = []
        daemon.run_once()
    known = mock_reader.return_value.commits_since.call_args.kwargs["known"]
    assert known == daemon._harvester_store.ingested_shas_among


# ── One GitReader per run: its range caches assume one pinned HEAD ───────────


def test_each_run_builds_its_own_git_reader():
    # root-claude (PR #16 re-review): GitReader caches the listed and the pending
    # commits of a pinned range. A reader kept across runs would serve the pending
    # list from before the previous run ingested part of it.
    daemon = _daemon()
    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        mock_reader.return_value.commits_since.return_value = []
        daemon.run_once()
        daemon.run_once()
    assert mock_reader.call_count == 2

# ── Paging failure paths (root-claude L3, PR #16 re-review) ─────────────────────


@pytest.fixture()
def daemon_logger_enabled(monkeypatch):
    # migrations/env.py calls logging.config.fileConfig(), which disables every logger
    # that already exists; once a DB test has run the migrations, the daemon's
    # warnings are dropped. Re-enable it for the test that asserts on them.
    import logging

    monkeypatch.setattr(logging.getLogger("chips.harvester.daemon"), "disabled", False)


@pytest.fixture()
def fresh_dir():
    # The project tmp_path (tests/conftest.py) is reused across runs and never
    # emptied; a repository built in it would grow commits from earlier runs.
    import shutil
    import tempfile
    from pathlib import Path

    path = Path(tempfile.mkdtemp(prefix="chips_daemon_paging_"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _dated_repo(path, days):
    """A real repository with one commit per entry of ``days``; returns the shas, oldest first."""
    import git

    repo = git.Repo.init(path)
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "Tester")
        cw.set_value("user", "email", "tester@example.invalid")
    shas = []
    for index, day in enumerate(days):
        (path / f"f{index}.txt").write_text(f"{index}\n")
        repo.index.add([f"f{index}.txt"])
        stamp = f"{1_767_268_800 + day * 86_400} +0000"
        shas.append(repo.index.commit(f"fix {index}", author_date=stamp, commit_date=stamp).hexsha)
    return repo, shas


def _ingest_into(truth: dict[str, str]):
    def ingest(commits):
        new = [commit for commit in commits if commit.sha not in truth]
        truth.update({commit.sha: commit.committed_at for commit in new})
        return new

    return ingest


def test_a_failure_on_page_two_keeps_page_one_and_the_next_run_resumes_after_it(fresh_dir):
    _, shas = _dated_repo(fresh_dir, (1, 2, 3, 4))
    truth: dict[str, str] = {}
    status_repo = MagicMock()
    conn = _conn()
    daemon = HarvesterDaemon(
        conn=conn,
        embedder=_embedder(),
        repo_path=str(fresh_dir),
        harvester_store=_truth_store(truth),
        status_repository=status_repo,
    )
    ingest = _ingest_into(truth)
    calls: list[list[str]] = []

    def failing_on_page_two(commits):
        calls.append([commit.sha for commit in commits])
        if len(calls) == 2:
            raise RuntimeError("page two failed")
        return ingest(commits)

    with patch("chips.harvester.daemon.GitIngestion") as ingestion:
        ingestion.return_value.ingest_commits.side_effect = failing_on_page_two
        with patch("chips.harvester.daemon.MemoryRepository"):
            with pytest.raises(RuntimeError, match="page two failed"):
                daemon.run_once(limit=2)
            # Page one was committed in its own transaction before page two began.
            assert conn.commit.call_count == 1
            assert sorted(truth) == sorted(shas[:2])
            status_repo.mark_failed.assert_called_once()
            status_repo.mark_succeeded.assert_not_called()

            daemon.run_once(limit=2)

    assert calls[2] == shas[2:4]
    assert sorted(truth) == sorted(shas)


def test_a_lease_lost_between_pages_stops_before_page_two_is_ingested(fresh_dir):
    _, shas = _dated_repo(fresh_dir, (1, 2, 3, 4))
    truth: dict[str, str] = {}
    status_repo = MagicMock()
    heartbeat_repo = MagicMock()
    conn = _conn()
    lease = {"held": True}
    conn.commit.side_effect = lambda: lease.update(held=False)  # the lease expires once page one commits
    heartbeat_repo.heartbeat.side_effect = lambda run_id: lease["held"]
    daemon = HarvesterDaemon(
        conn=conn,
        embedder=_embedder(),
        repo_path=str(fresh_dir),
        harvester_store=_truth_store(truth),
        status_repository=status_repo,
        heartbeat_status_repository=heartbeat_repo,
    )

    with patch("chips.harvester.daemon.GitIngestion") as ingestion:
        ingestion.return_value.ingest_commits.side_effect = _ingest_into(truth)
        with patch("chips.harvester.daemon.MemoryRepository"):
            with pytest.raises(RuntimeError, match="harvester lease was lost"):
                daemon.run_once(limit=2)

    assert ingestion.return_value.ingest_commits.call_count == 1
    assert sorted(truth) == sorted(shas[:2])
    status_repo.mark_failed.assert_called_once()
    status_repo.mark_succeeded.assert_not_called()

# ── A capped run says when commits remain, and the polling loop drains them ────


def test_a_capped_run_reports_how_many_commits_remain(fresh_dir):
    _, shas = _dated_repo(fresh_dir, (1, 2, 3, 4, 5))
    truth: dict[str, str] = {}
    daemon = HarvesterDaemon(
        conn=_conn(),
        embedder=_embedder(),
        repo_path=str(fresh_dir),
        harvester_store=_truth_store(truth),
    )
    seen = []
    with patch("chips.harvester.daemon.GitIngestion") as ingestion:
        ingestion.return_value.ingest_commits.side_effect = _ingest_into(truth)
        with patch("chips.harvester.daemon.MemoryRepository"):
            for _ in shas:
                daemon.run_once(limit=1, max_pages=1)
                seen.append((daemon.more_pending, daemon.pending_after_run, daemon.ingested_in_last_run))

    assert seen == [(True, 4, 1), (True, 3, 1), (True, 2, 1), (True, 1, 1), (False, 0, 1)]


def _scripted_runs(daemon, outcomes):
    """Replace run_once with runs that end with the given (pending, ingested) counts."""
    remaining = list(outcomes)

    def run_once(**_kwargs):
        daemon.pending_after_run, daemon.ingested_in_last_run = remaining.pop(0)
        return 0

    return patch.object(daemon, "run_once", side_effect=run_once)


def test_the_polling_loop_does_not_wait_while_a_capped_run_left_commits():
    daemon = _daemon()
    with _scripted_runs(daemon, [(5, 10), (0, 5)]) as run_once:
        with patch("chips.harvester.daemon.time.sleep", side_effect=KeyboardInterrupt) as sleep:
            with pytest.raises(KeyboardInterrupt):
                daemon.run()
    assert run_once.call_count == 2
    sleep.assert_called_once()


def test_the_polling_loop_waits_when_a_capped_run_made_no_progress(caplog, daemon_logger_enabled):
    # A run that ingested nothing must not be repeated at once, or the loop spins,
    # and the unexpected state is logged rather than silent.
    import logging

    daemon = _daemon()
    with _scripted_runs(daemon, [(5, 0)]) as run_once:
        with patch("chips.harvester.daemon.time.sleep", side_effect=KeyboardInterrupt):
            with caplog.at_level(logging.WARNING, logger="chips.harvester.daemon"):
                with pytest.raises(KeyboardInterrupt):
                    daemon.run()
    assert run_once.call_count == 1
    assert any("none ingested" in record.getMessage() for record in caplog.records)


def test_a_failed_run_reports_nothing_pending():
    daemon = _daemon()
    daemon.pending_after_run, daemon.ingested_in_last_run = 5, 3  # left by an earlier run
    with patch("chips.harvester.daemon.GitReader") as mock_reader:
        mock_reader.return_value.commits_since.side_effect = RuntimeError("boom")
        with pytest.raises(RuntimeError):
            daemon.run_once(max_pages=1)
    assert (daemon.more_pending, daemon.pending_after_run, daemon.ingested_in_last_run) == (False, 0, 0)


def test_the_remaining_count_leaves_out_relisted_commits_already_in_truth(fresh_dir):
    # R10 history: after the future-dated second commit is ingested, each run
    # lists again commits already in truth. Only pending ones count as remaining.
    _, shas = _dated_repo(fresh_dir, (1, 100, 2, 3, 4))
    truth: dict[str, str] = {}
    daemon = HarvesterDaemon(
        conn=_conn(),
        embedder=_embedder(),
        repo_path=str(fresh_dir),
        harvester_store=_truth_store(truth),
    )
    remaining = []
    with patch("chips.harvester.daemon.GitIngestion") as ingestion:
        ingestion.return_value.ingest_commits.side_effect = _ingest_into(truth)
        with patch("chips.harvester.daemon.MemoryRepository"):
            for _ in shas:
                daemon.run_once(limit=1, max_pages=1)
                remaining.append(daemon.pending_after_run)

    assert remaining == [4, 3, 2, 1, 0]
    assert sorted(truth) == sorted(shas)


# ── Q18: a cursor commit pruned from the repository does not wedge polling ─────


def test_a_cursor_pruned_from_the_repository_falls_back_to_the_whole_history(
    fresh_dir, caplog, daemon_logger_enabled
):
    # The cursor is the date-latest ingested commit. A future-dated commit on a
    # branch that was reset away and garbage-collected no longer exists, so
    # `cursor..HEAD` failed on every poll (git exit 128) and ingestion stopped for
    # good. The run now lists from the root; commits already in truth are dropped
    # (R10), so only the new ones are ingested.
    import logging

    repo, shas = _dated_repo(fresh_dir, (1, 2))
    (fresh_dir / "x.txt").write_text("x\n")
    repo.index.add(["x.txt"])
    stamp = f"{1_767_268_800 + 100 * 86_400} +0000"
    pruned = repo.index.commit("x", author_date=stamp, commit_date=stamp).hexsha
    truth: dict[str, str] = {}
    ingest = _ingest_into(truth)
    daemon = HarvesterDaemon(
        conn=_conn(),
        embedder=_embedder(),
        repo_path=str(fresh_dir),
        harvester_store=_truth_store(truth),
    )
    calls: list[list[str]] = []

    def recording(commits):
        calls.append([commit.sha for commit in commits])
        return ingest(commits)

    with patch("chips.harvester.daemon.GitIngestion") as ingestion:
        ingestion.return_value.ingest_commits.side_effect = recording
        with patch("chips.harvester.daemon.MemoryRepository"):
            daemon.run_once(limit=10)
            assert daemon._last_ingested_sha() == pruned

            repo.git.reset("--hard", shas[1])
            (fresh_dir / "c.txt").write_text("c\n")
            repo.index.add(["c.txt"])
            stamp = f"{1_767_268_800 + 3 * 86_400} +0000"
            new = repo.index.commit("c", author_date=stamp, commit_date=stamp).hexsha
            repo.git.reflog("expire", "--expire=now", "--all")
            repo.git.gc("--prune=now")

            with caplog.at_level(logging.WARNING, logger="chips.harvester.daemon"):
                daemon.run_once(limit=10)
                assert daemon.ingested_in_last_run == 1
                daemon.run_once(limit=10)  # the next poll also succeeds, with nothing new
                assert daemon.ingested_in_last_run == 0

    assert new in truth
    assert calls[1:] == [[new]]  # only the new commit; history already in truth is dropped
    assert any(pruned in record.getMessage() for record in caplog.records)
