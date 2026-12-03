from __future__ import annotations
from collections.abc import Mapping
from datetime import datetime

import psycopg

from chips.compiler.fragility import fragility_inputs, fragility_score
from chips.harvester.git_reader import CommitRecord, GitReader
from chips.harvester.signals import classify_generated_kind, cochange_entropy_for_file
from chips.harvester.storage import HarvesterStore, PostgresHarvesterStore


def _truth_order(commit: CommitRecord) -> tuple[datetime, str]:
    """The key truth_commits() orders by: committed_at as an instant, then sha."""
    committed_at = commit.committed_at
    if isinstance(committed_at, str):
        committed_at = datetime.fromisoformat(committed_at)
    if committed_at.tzinfo is None or committed_at.utcoffset() is None:
        raise ValueError(
            f"commit {commit.sha} has a committed_at with no UTC offset; "
            "GitReader reads git %aI, which always carries one, so the record is malformed"
        )
    return committed_at, commit.sha


class GitIngestion:
    def __init__(self, conn: psycopg.Connection | HarvesterStore) -> None:
        if isinstance(conn, HarvesterStore):
            self._store = conn
        else:
            self._store = PostgresHarvesterStore(conn)

    def ingest_commits(self, commits: list[CommitRecord]) -> list[CommitRecord]:
        """Ingest ``commits`` and return the ones that were new to truth.

        A commit already in truth was fully ingested, its memory included, in the
        transaction that first inserted it, so a caller writes nothing more for it.
        """
        if not commits:
            return []
        inserted = self._upsert_commits(commits)
        # The defect corpus is a keyed upsert rebuilt from truth, so it is safe
        # for every commit in the batch.
        self._upsert_defect_corpus(commits)
        # H6: cochange frequency and churn are running sums. A commit already in
        # truth (replay_range re-reads one) was folded in when it was first
        # inserted, in the same transaction, so folding it again double-counts.
        if inserted:
            self._fold_cochange_and_file_signals(inserted)
        return inserted

    def rebuild_derived_from_truth(self) -> None:
        commits = self._store.truth_commits()
        try:
            self._store.clear_derived_tables()
            if commits:
                # Same fold as normal ingestion. Snapshots are as of their own
                # commit, so one rebuild batch reproduces any incremental batching.
                self._upsert_defect_corpus(commits)
                self._fold_cochange_and_file_signals(commits)
        except Exception:
            self._store.rollback()
            raise
        else:
            self._store.commit()

    def _upsert_commits(self, commits: list[CommitRecord]) -> list[CommitRecord]:
        return self._store.append_git_commits(commits)

    def _upsert_cochange_pairs(self, commits: list[CommitRecord]) -> None:
        reader = GitReader.__new__(GitReader)
        pairs = reader._compute_cochange_pairs(commits)
        self._store.merge_cochange_pairs(pairs)

    def _upsert_defect_corpus(self, commits: list[CommitRecord]) -> None:
        self._store.rebuild_defect_corpus_for_shas([commit.sha for commit in commits])

    def _fold_cochange_and_file_signals(self, commits: list[CommitRecord]) -> None:
        # Fold oldest first, in the order truth_commits() gives a rebuild
        # (committed_at, sha); GitReader hands over git log order, newest first.
        commits = sorted(commits, key=_truth_order)
        # Read partner counts before this batch's pairs are merged; the signal
        # fold then advances them commit by commit in memory.
        partners = self._partner_frequencies_before(commits)
        self._upsert_cochange_pairs(commits)
        self._upsert_file_signals(commits, partners)

    def _partner_frequencies_before(
        self, commits: list[CommitRecord]
    ) -> dict[str, dict[str, float]]:
        # One read per distinct file per batch (the N+1 guard: ~48k reads on
        # spacemate_chat_system collapsed to a few thousand).
        # Generated files always score 0.0, so they need no read.
        paths = sorted(
            {
                path
                for commit in commits
                for path in commit.files_changed
                if classify_generated_kind(path) is None
            }
        )
        return {path: dict(self._store.partner_frequencies(path)) for path in paths}

    def _upsert_file_signals(
        self,
        commits: list[CommitRecord],
        partners: dict[str, dict[str, float]],
    ) -> None:
        """Fold file signals commit by commit, each snapshot as of its own commit (H7).

        ``partners`` holds every touched file's partner counts as they stood before
        ``commits``. Each commit's pairs are applied before its signals are taken,
        so a snapshot at basis_sha never sees a later co-change, and the values do
        not depend on how commits were split into batches: truth stores commits,
        not batches, so a rebuild reproduces incremental ingestion exactly.
        """
        reader = GitReader.__new__(GitReader)
        for commit in commits:
            for file_a, file_b, frequency in reader._compute_cochange_pairs([commit]):
                # A set, so a self-pair (a path listed twice) counts once, as
                # the stored row does in partner_frequencies.
                for left, right in {(file_a, file_b), (file_b, file_a)}:
                    counts = partners.setdefault(left, {})
                    counts[right] = counts.get(right, 0.0) + frequency
            signals = reader._compute_file_signals([commit])
            for signal in signals:
                generated_kind = signal.generated_kind or classify_generated_kind(signal.file_path)
                cochange_entropy = self._compute_stored_cochange_entropy(
                    signal.file_path, generated_kind, partners.get(signal.file_path, {})
                )
                self._store.upsert_file_signal(
                    file_path=signal.file_path,
                    churn_score=signal.churn_score,
                    cochange_entropy=cochange_entropy,
                    generated_kind=generated_kind,
                )
                self._snapshot_file_signal(
                    basis_sha=commit.sha,
                    file_path=signal.file_path,
                    churn_score=signal.churn_score,
                    cochange_entropy=cochange_entropy,
                    generated_kind=generated_kind,
                )

    def _snapshot_file_signal(
        self,
        *,
        basis_sha: str,
        file_path: str,
        churn_score: float,
        cochange_entropy: float,
        generated_kind: str | None,
    ) -> None:
        fragility = fragility_score(churn_score, cochange_entropy, None)
        inputs = fragility_inputs(churn_score, cochange_entropy, None)
        self._store.snapshot_file_signal(
            basis_sha=basis_sha,
            file_path=file_path,
            churn_score=churn_score,
            cochange_entropy=cochange_entropy,
            generated_kind=generated_kind,
            fragility=fragility,
            fragility_complete=inputs["complete"],
            fragility_inputs_present=inputs["present"],
            fragility_inputs_missing=inputs["missing"],
        )

    def _compute_stored_cochange_entropy(
        self,
        file_path: str,
        generated_kind: str | None,
        partner_frequencies: Mapping[str, float],
    ) -> float:
        if generated_kind is not None:
            return 0.0
        return cochange_entropy_for_file(file_path, partner_frequencies)
