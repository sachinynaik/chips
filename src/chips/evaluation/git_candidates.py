"""Extract replay candidates from local Git history without task-text inference."""

from __future__ import annotations

import subprocess
from pathlib import Path

from chips.evaluation.candidates import ReplayCandidate, candidate_from_commit


_FIELD_SEPARATOR = "\x1f"
_RECORD_SEPARATOR = "\x1d"


def parse_git_log_candidates(raw_log: str) -> tuple[ReplayCandidate, ...]:
    """Parse the explicit header/path stream emitted by ``read_git_log_candidates``."""
    candidates: list[ReplayCandidate] = []
    for record in (record for record in raw_log.split(_RECORD_SEPARATOR) if record.strip()):
        header, separator, path_block = record.strip().partition("\n")
        if not separator:
            continue
        fields = header.split(_FIELD_SEPARATOR)
        if len(fields) != 3:
            raise ValueError("git log candidate header must contain SHA, parents, and subject")
        accepted_revision, parents, subject = fields
        parent_revisions = parents.split()
        if not parent_revisions:
            continue  # The root commit has no pre-fix revision to replay.
        changed_paths = tuple(path.strip() for path in path_block.splitlines() if path.strip())
        if not changed_paths:
            continue
        candidates.append(
            candidate_from_commit(
                accepted_revision=accepted_revision,
                parent_revision=parent_revisions[0],
                subject=subject,
                changed_paths=changed_paths,
            )
        )
    return tuple(candidates)


def read_git_log_candidates(repository: Path, *, limit: int) -> tuple[ReplayCandidate, ...]:
    """Read a bounded candidate inventory from a local repository's history."""
    if limit < 1:
        raise ValueError("limit must be at least one")
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repository),
            "log",
            f"-n{limit}",
            "--name-only",
            "--format=%x1d%H%x1f%P%x1f%s",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,  # E8
    )
    return parse_git_log_candidates(result.stdout)
