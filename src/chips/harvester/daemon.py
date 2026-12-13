from __future__ import annotations

import logging
import math
import time
from typing import Protocol
from uuid import UUID

import psycopg

from chips.harvester.extractor import CommitMemoryExtractor
from chips.harvester.git_reader import GitReader
from chips.harvester.ingestion import GitIngestion
from chips.harvester.lease import (
    DEFAULT_ACTIVE_LEASE_TIMEOUT_SECONDS,
    validate_active_lease_timeout,
)
from chips.harvester.repository_scope import RepositoryScope
from chips.harvester.storage import HarvesterStore, PostgresHarvesterStore
from chips.harvester.embedding import TextEmbedder, embedding_space_identity
from chips.memory.repository import MemoryRepository
from chips.harvester.status_repository import HarvesterStatusRepository

logger = logging.getLogger(__name__)

# Number of commit contents sent to the embedder per embed_batch() call. Keeps
# a huge backfill from sending one giant HTTP request while still collapsing
# what used to be one round-trip per commit into a handful of round-trips.
_EMBED_BATCH_SIZE = 64

# R1: pages one polling run may read. The run then ends (and is marked succeeded)
# and the next poll continues from the cursor, so a large backlog never holds
# the lease for one run of hours. Explicit backfills (run_once without a cap)
# still read every pending page.
DEFAULT_MAX_PAGES_PER_RUN = 10


class HeartbeatStatusWriter(Protocol):
    """The isolated writer permitted to commit active lease heartbeats."""

    def heartbeat(self, run_id: UUID) -> bool: ...


def _require_embed_batch_within_lease(embedder: object, lease_timeout_seconds: float) -> None:
    """Bound one embed_batch call, the unit between lease refreshes, by the lease (H8).

    The lease is refreshed once per _EMBED_BATCH_SIZE chunk. An embedder that
    splits a chunk into several HTTP requests gives each the full timeout, so
    the worst case is requests x timeout, not one request.
    """
    request_timeout = getattr(embedder, "timeout_seconds", None)
    if not isinstance(request_timeout, (int, float)) or isinstance(request_timeout, bool):
        return
    texts_per_request = getattr(embedder, "max_texts_per_request", None)
    requests = (
        math.ceil(_EMBED_BATCH_SIZE / texts_per_request)
        if isinstance(texts_per_request, int)
        and not isinstance(texts_per_request, bool)
        and texts_per_request > 0
        else 1
    )
    if requests * request_timeout >= lease_timeout_seconds:
        raise ValueError(
            "embedding timeout must be below active lease timeout so a heartbeat cannot "
            f"expire mid-batch: one embed_batch of {_EMBED_BATCH_SIZE} texts makes "
            f"{requests} requests of up to {request_timeout:g}s each, against a "
            f"{lease_timeout_seconds:g}s lease"
        )


class HarvesterDaemon:
    def __init__(
        self,
        conn: psycopg.Connection,
        embedder: TextEmbedder,
        repo_path: str,
        poll_interval: int = 60,
        extractor: CommitMemoryExtractor | None = None,
        harvester_store: HarvesterStore | None = None,
        status_repository: HarvesterStatusRepository | None = None,
        heartbeat_status_repository: HeartbeatStatusWriter | None = None,
        active_lease_timeout_seconds: float = DEFAULT_ACTIVE_LEASE_TIMEOUT_SECONDS,
        repository_scope: RepositoryScope | None = None,
        max_pages_per_run: int = DEFAULT_MAX_PAGES_PER_RUN,
    ) -> None:
        _require_page_cap(max_pages_per_run)
        active_lease_timeout_seconds = validate_active_lease_timeout(
            active_lease_timeout_seconds
        )
        _require_embed_batch_within_lease(embedder, active_lease_timeout_seconds)
        self._conn = conn
        self._embedder = embedder
        self._repo_path = repo_path
        self._poll_interval = poll_interval
        self._extractor = extractor or CommitMemoryExtractor()
        self._harvester_store = harvester_store or PostgresHarvesterStore(
            conn, repository_scope=repository_scope
        )
        self._status_repository = status_repository or HarvesterStatusRepository(conn)
        self._heartbeat_status_repository = heartbeat_status_repository
        self._max_pages_per_run = max_pages_per_run
        # What the last run_once left: commits still pending after a page-cap stop
        # (0 otherwise, and after a failure), and commits it newly ingested
        # (replay_range adds to the latter too; run_once resets both at its start).
        self.pending_after_run = 0
        self.ingested_in_last_run = 0

    @property
    def more_pending(self) -> bool:
        """The last run stopped at its page cap with commits still pending."""
        return self.pending_after_run > 0

    def run_once(self, limit: int = 100, *, max_pages: int | None = None) -> int:
        """Process new commits since last run. Returns count of memories written.

        `limit` is the page size: each page of at most `limit` commits is
        ingested and committed in its own transaction. One run reads every
        commit pending in the range pinned at its start, oldest first, so a
        backlog larger than `limit` is never skipped (P2). Commits that land
        while the run is going are left for the next run.

        `max_pages` (None: no cap) ends the run after that many pages; the next
        run continues from the cursor, which only ever sits on a prefix closed
        under parents, so nothing is skipped (R1).

        R10: the cursor is the date-latest ingested commit, so the listed range
        can hold commits already in truth (a future-dated commit, or a merged
        branch). They are dropped before paging; otherwise they filled every
        capped page, nothing new was ingested and each run still succeeded.
        """
        if limit < 1:
            raise ValueError("commit page limit must be at least one")
        if max_pages is not None:
            _require_page_cap(max_pages)
        self.pending_after_run = 0
        self.ingested_in_last_run = 0
        run_id = self._status_repository.mark_started(
            poll_interval_seconds=self._poll_interval
        )
        try:
            since_sha = self._last_ingested_sha()
            reader = GitReader(self._repo_path)
            if since_sha is not None and not reader.has_commit(since_sha):
                # Q18: the cursor commit was pruned (a reset branch, then gc), so
                # `cursor..HEAD` would fail on every poll. List from the root:
                # commits already in truth are dropped below (R10).
                logger.warning(
                    "Harvester cursor %s is not in the repository; listing the whole history",
                    since_sha,
                )
                since_sha = None
            until_sha = reader.head_sha()
            written = 0
            offset = 0
            pages = 0
            while True:
                commits = reader.commits_since(
                    since_sha=since_sha,
                    limit=limit,
                    until_sha=until_sha,
                    offset=offset,
                    known=self._harvester_store.ingested_shas_among,
                )
                pages += 1
                # The reader returns exactly the listed slice or raises (R3), so a
                # short page is the end of the pinned range.
                last_page = len(commits) < limit or pages == max_pages
                remaining = 0
                if pages == max_pages and len(commits) == limit:
                    # Counted before the page is processed, so nothing can fail
                    # after the run was marked succeeded.
                    pending = reader.pending_count(
                        since_sha, until_sha, self._harvester_store.ingested_shas_among
                    )
                    remaining = max(0, pending - offset - len(commits))
                written += self._process_commits(commits, run_id, finalize_status=last_page)
                if last_page:
                    self.pending_after_run = remaining
                    return written
                offset += len(commits)
        except Exception as exc:
            self._mark_run_failed(exc, run_id)
            raise

    def replay_range(
        self,
        *,
        start_exclusive_sha: str,
        end_inclusive_sha: str,
        limit: int,
        run_id: UUID,
        finalize_status: bool = True,
    ) -> int:
        """Replay one operator-approved, immutable commit range, all of it.

        `limit` is the page size. M1: one newest-first read of `limit` commits
        left the oldest commits of a longer range unreplayed, and nothing said so.
        Each page commits on its own; a failed page leaves earlier pages in
        truth, and re-running the replay skips them (they are not new to truth).

        Replay writes no memory for a commit already in truth, so it cannot
        regenerate lost or re-embedded memories (L22).
        """
        try:
            reader = GitReader(self._repo_path)
            written = 0
            offset = 0
            while True:
                commits = reader.commits_between(
                    start_exclusive_sha=start_exclusive_sha,
                    end_inclusive_sha=end_inclusive_sha,
                    limit=limit,
                    offset=offset,
                )
                last_page = len(commits) < limit
                written += self._process_commits(
                    commits,
                    run_id,
                    finalize_status=finalize_status and last_page,
                )
                if last_page:
                    return written
                offset += len(commits)
        except Exception as exc:
            if finalize_status:
                self._mark_run_failed(exc, run_id)
            else:
                # H1: the recovery controller owns this lease and blocks it for
                # manual resume; marking it failed here would make that miss.
                self._conn.rollback()
            raise

    def run(self) -> None:
        """Poll indefinitely, processing new commits each cycle."""
        logger.info("Harvester daemon started (interval=%ss)", self._poll_interval)
        while True:
            try:
                count = self.run_once(max_pages=self._max_pages_per_run)
                if count:
                    logger.info("Harvested %d memories", count)
                # A run stopped by its page cap left commits behind: start the next
                # run now instead of waiting a poll interval per page cap. Only when
                # it ingested something, so a run that cannot progress never spins.
                if self.more_pending and self.ingested_in_last_run > 0:
                    logger.info(
                        "Page cap reached with %d commits pending; continuing",
                        self.pending_after_run,
                    )
                    continue
                if self.more_pending:
                    # Not expected: a capped page of pending commits is ingested.
                    logger.warning(
                        "Page cap reached with %d commits pending but none ingested; "
                        "waiting a poll interval",
                        self.pending_after_run,
                    )
            except Exception:
                logger.exception("Harvester error — will retry next cycle")
            time.sleep(self._poll_interval)

    def _last_ingested_sha(self) -> str | None:
        return self._harvester_store.latest_ingested_sha()

    def _process_commits(
        self,
        commits,
        run_id: UUID,
        *,
        finalize_status: bool = True,
    ) -> int:
        self._refresh_lease(run_id)
        if not commits:
            if finalize_status:
                self._mark_run_succeeded(run_id)
            return 0

        # Only commits new to truth get a memory. A re-read one (the date cursor
        # re-reads a rebased HEAD; replay_range re-reads a whole range) got its
        # memory with its truth row, in the same transaction: writing it again
        # would duplicate it, as H6 says for the running sums.
        new_commits = GitIngestion(self._harvester_store).ingest_commits(commits)
        self.ingested_in_last_run += len(new_commits)
        self._refresh_lease(run_id)

        repo = MemoryRepository(self._conn)
        records = []
        for commit in new_commits:
            record = self._extractor.extract(commit)
            if record is not None:
                records.append(record)
        self._refresh_lease(run_id)

        for start in range(0, len(records), _EMBED_BATCH_SIZE):
            chunk = records[start : start + _EMBED_BATCH_SIZE]
            self._refresh_lease(run_id)
            embeddings = self._embedder.embed_batch([record.content for record in chunk])
            if len(embeddings) != len(chunk):
                raise ValueError(
                    f"expected {len(chunk)} embeddings, received {len(embeddings)}"
                )
            embedding_space = _embedding_space_identity(self._embedder)
            for record, embedding in zip(chunk, embeddings):
                record.embedding = embedding
                record.embedding_space = (
                    dict(embedding_space) if embedding_space is not None else None
                )

        for record in records:
            repo.insert(record)

        self._conn.commit()
        if finalize_status:
            self._mark_run_succeeded(run_id)
        return len(records)

    def _mark_run_succeeded(self, run_id: UUID) -> None:
        if not self._status_repository.mark_succeeded(
            run_id,
            poll_interval_seconds=self._poll_interval,
        ):
            logger.warning("Harvester run %s lost its lease before success", run_id)

    def _mark_run_failed(self, exc: Exception, run_id: UUID) -> None:
        self._conn.rollback()
        if not self._status_repository.mark_failed(
            str(exc),
            run_id,
            poll_interval_seconds=self._poll_interval,
        ):
            logger.warning("Harvester run %s lost its lease before failure", run_id)

    def _refresh_lease(self, run_id: UUID) -> None:
        """Commit liveness only through the isolated status writer."""
        if self._heartbeat_status_repository is None:
            return
        if not self._heartbeat_status_repository.heartbeat(run_id):
            raise RuntimeError("harvester lease was lost")


def _require_page_cap(max_pages: int) -> None:
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
        raise ValueError("the page cap per run must be a positive integer")


def _embedding_space_identity(embedder: TextEmbedder) -> dict[str, object] | None:
    """Compatibility seam for daemon-specific provenance tests."""
    return embedding_space_identity(embedder)
