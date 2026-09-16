"""Turn accepted commits into replay candidates without inventing task inputs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from chips.evaluation.replay import HistoricalTask


CandidateStatus = Literal["needs_task_source"]


@dataclass(frozen=True)
class ReplayCandidate:
    """Accepted-change metadata that cannot be evaluated until independently sourced."""

    accepted_revision: str
    parent_revision: str
    subject: str
    changed_paths: tuple[str, ...]
    relevant_tests: tuple[str, ...]
    status: CandidateStatus = "needs_task_source"
    task_text: None = None


def candidate_from_commit(
    *,
    accepted_revision: str,
    parent_revision: str,
    subject: str,
    changed_paths: tuple[str, ...],
) -> ReplayCandidate:
    """Create held-out truth from one accepted commit without deriving task text from it."""
    if not accepted_revision.strip() or not parent_revision.strip():
        raise ValueError("accepted_revision and parent_revision are required")
    if accepted_revision == parent_revision:
        raise ValueError("accepted_revision and parent_revision must be distinct")
    if not changed_paths:
        raise ValueError("changed_paths are required")
    if any(not path or "\\" in path or path.startswith("/") or ":" in path for path in changed_paths):
        raise ValueError("changed_paths must contain repository-relative POSIX paths")
    if len(set(changed_paths)) != len(changed_paths):
        raise ValueError("changed_paths must not contain duplicates")
    return ReplayCandidate(
        accepted_revision=accepted_revision,
        parent_revision=parent_revision,
        subject=subject,
        changed_paths=changed_paths,
        relevant_tests=tuple(path for path in changed_paths if path.startswith("tests/")),
    )


def promote_candidate(
    candidate: ReplayCandidate,
    *,
    task_text: str,
    source_refs: tuple[str, ...],
    task_kind: str = "unknown",
) -> HistoricalTask:
    """Promote only when an issue, report, or pre-fix test independently states the task."""
    if not task_text.strip() or not source_refs:
        raise ValueError("a pre-fix task source and source_refs are required")
    return HistoricalTask(
        task_id=f"commit:{candidate.accepted_revision}",
        task_text=task_text,
        pre_fix_revision=candidate.parent_revision,
        accepted_revision=candidate.accepted_revision,
        expected_paths=candidate.changed_paths,
        relevant_tests=candidate.relevant_tests,
        task_kind=task_kind,
        source_refs=source_refs,
    )
