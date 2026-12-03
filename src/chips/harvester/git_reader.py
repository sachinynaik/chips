from __future__ import annotations
from dataclasses import dataclass, field
import math
import re

from chips.harvester.signals import classify_generated_kind, cochange_entropy_for_file


@dataclass
class CommitRecord:
    sha: str
    author: str
    committed_at: str
    message: str
    files_changed: list[str] = field(default_factory=list)


@dataclass
class CochangePair:
    file_a: str
    file_b: str
    frequency: int


@dataclass
class FileSignal:
    file_path: str
    churn_count: int
    churn_score: float
    cochange_entropy: float = 0.0
    generated_kind: str | None = None


# The format MUST emit the same separators _parse_log splits on: a `===` line
# before each commit header and a `---` line after it (then --name-only appends
# the file list). Without them `git log` output has no separators, the whole log
# parses as a single block, and only the first commit (no files) is returned.
_COMMIT_SEP = "==="
_FILE_SEP = "---"
_LOG_FORMAT = f"{_COMMIT_SEP}%n%H|%an|%aI|%s%n{_FILE_SEP}"

# A commit touching more files than this is a bulk/generated operation (mass
# import, codegen dump, license-header sweep, vendored drop). Its files did not
# meaningfully "co-evolve", so pairing them adds only noise to co-change entropy
# — and it is O(N^2): one real 8.9k-file commit implies ~40M pairs, hours of
# inserts in a single transaction. Above this bound we still count churn but skip
# the co-change pairing entirely.
_MAX_FILES_FOR_COCHANGE = 100


_SHA = re.compile(r"[0-9a-fA-F]{7,64}")

# Commits per `git log --no-walk` call: 500 full SHAs keep the command line near
# 20k characters, under the Windows 32k limit.
_LOG_CHUNK = 500


def _require_sha(value: str) -> str:
    """H9: range ends reach `git log` argv; only a hex commit id may get there."""
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise ValueError(f"{value!r} is not a commit SHA")
    return value


class GitReader:
    def __init__(self, repo_path: str) -> None:
        import git
        self._repo = git.Repo(repo_path)

    def head_sha(self) -> str:
        """The commit HEAD points at now; a run pins its range to it."""
        return self._repo.git.rev_parse("--verify", "HEAD^{commit}").strip()

    def commits_since(
        self,
        since_sha: str | None = None,
        limit: int = 100,
        *,
        until_sha: str | None = None,
        offset: int = 0,
    ) -> list[CommitRecord]:
        """One page of the commits in ``since_sha..until_sha`` (``HEAD`` when
        ``until_sha`` is None), oldest first with every parent before its children.

        P2: ``git log --max-count`` is newest first, so a backlog larger than
        ``limit`` returned only its newest commits and the cursor then skipped the
        rest for good. Pages are now cut from the oldest end, and ``offset`` walks
        one range pinned by ``until_sha`` without gaps or repeats.
        """
        if limit < 1:
            raise ValueError("commit page limit must be at least one")
        if offset < 0:
            raise ValueError("commit page offset must not be negative")
        end = _require_sha(until_sha) if until_sha is not None else "HEAD"
        revision_range = f"{_require_sha(since_sha)}..{end}" if since_sha else end
        listed = self._repo.git.rev_list("--reverse", "--topo-order", "--end-of-options", revision_range)
        return self._read_commits(listed.split()[offset : offset + limit])

    def _read_commits(self, shas: list[str]) -> list[CommitRecord]:
        """Read the given commits in the given order, in argv-sized chunks."""
        commits: list[CommitRecord] = []
        for start in range(0, len(shas), _LOG_CHUNK):
            chunk = shas[start : start + _LOG_CHUNK]
            raw = self._repo.git.log(
                "--no-walk=unsorted", f"--format={_LOG_FORMAT}", "--name-only", "--end-of-options", *chunk
            )
            commits.extend(self._parse_log(raw))
        return commits

    def commits_between(
        self,
        *,
        start_exclusive_sha: str,
        end_inclusive_sha: str,
        limit: int,
    ) -> list[CommitRecord]:
        """Read one explicit replay range without following a moving ``HEAD``."""
        if not start_exclusive_sha.strip() or not end_inclusive_sha.strip():
            raise ValueError("replay range SHA values must not be empty")
        if limit < 1:
            raise ValueError("replay range limit must be at least one")
        args = [
            f"--max-count={limit}",
            f"--format={_LOG_FORMAT}",
            "--name-only",
            "--end-of-options",
            f"{_require_sha(start_exclusive_sha)}..{_require_sha(end_inclusive_sha)}",
        ]
        raw = self._repo.git.log(*args)
        return self._parse_log(raw)

    def _parse_log(self, raw: str) -> list[CommitRecord]:
        commits: list[CommitRecord] = []
        for block in raw.strip().split(_COMMIT_SEP):
            block = block.strip()
            if not block:
                continue
            lines = block.splitlines()
            header = lines[0].strip()
            if not header:
                continue
            parts = header.split("|", 3)
            if len(parts) < 4:
                continue
            sha, author, committed_at, message = parts

            files: list[str] = []
            in_files = False
            for line in lines[1:]:
                line = line.strip()
                if line == _FILE_SEP:
                    in_files = True
                    continue
                if in_files and line:
                    files.append(line)

            commits.append(CommitRecord(
                sha=sha.strip(),
                author=author.strip(),
                committed_at=committed_at.strip(),
                message=message.strip(),
                files_changed=files,
            ))
        return commits

    def _compute_cochange_pairs(self, commits: list[CommitRecord]) -> list[tuple[str, str, int]]:
        freq: dict[tuple[str, str], int] = {}
        for commit in commits:
            files = sorted(commit.files_changed)
            if len(files) > _MAX_FILES_FOR_COCHANGE:
                continue
            for i, fa in enumerate(files):
                for fb in files[i + 1:]:
                    key = (fa, fb)
                    freq[key] = freq.get(key, 0) + 1
        return [(a, b, f) for (a, b), f in freq.items()]

    def _compute_file_signals(self, commits: list[CommitRecord]) -> list[FileSignal]:
        churn: dict[str, int] = {}
        partner_freq: dict[str, dict[str, int]] = {}
        for commit in commits:
            files = sorted(set(commit.files_changed))
            for f in files:
                churn[f] = churn.get(f, 0) + 1
            if len(files) > _MAX_FILES_FOR_COCHANGE:
                continue
            for i, fa in enumerate(files):
                for fb in files[i + 1:]:
                    partner_freq.setdefault(fa, {})
                    partner_freq.setdefault(fb, {})
                    partner_freq[fa][fb] = partner_freq[fa].get(fb, 0) + 1
                    partner_freq[fb][fa] = partner_freq[fb].get(fa, 0) + 1
        max_count = max(churn.values(), default=1)
        return [
            FileSignal(
                file_path=fp,
                churn_count=count,
                churn_score=math.log(1 + count) / math.log(1 + max_count),
                cochange_entropy=cochange_entropy_for_file(fp, partner_freq.get(fp, {})),
                generated_kind=classify_generated_kind(fp),
            )
            for fp, count in churn.items()
        ]


def _normalized_entropy(frequencies) -> float:
    from chips.harvester.signals import normalized_entropy

    return normalized_entropy(frequencies)
