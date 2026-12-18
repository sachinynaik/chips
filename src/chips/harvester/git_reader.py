from __future__ import annotations
from collections.abc import Callable, Collection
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


# M2: fields and paths are NUL-delimited (`-z`), so no subject, author or path
# can split a record, and paths come back verbatim instead of quoted. A commit's
# tokens are sha, author, date, subject, then its paths (the first one prefixed
# by a newline); the next requested sha starts the next commit.
_LOG_FORMAT = "%H%x00%an%x00%aI%x00%s"
# A commit touching more files than this is a bulk/generated operation (mass
# import, codegen dump, license-header sweep, vendored drop). Its files did not
# meaningfully "co-evolve", so pairing them adds only noise to co-change entropy
# — and it is O(N^2): one real 8.9k-file commit implies ~40M pairs, hours of
# inserts in a single transaction. Above this bound we still count churn but skip
# the co-change pairing entirely.
_MAX_FILES_FOR_COCHANGE = 100


_SHA = re.compile(r"[0-9a-fA-F]{7,64}")

# Characters of commit ids per `git log --no-walk` call. The Windows command line
# holds 32,767; this leaves room for the other arguments. A chunk is sized from
# the id length, so SHA-256 ids (64 hex) stay under it as well as SHA-1 (R8).
_LOG_ARGV_BUDGET = 20_000


def _log_chunk(shas: list[str]) -> int:
    return max(1, _LOG_ARGV_BUDGET // (max(len(sha) for sha in shas) + 1))


def _check_page(limit: int, offset: int) -> None:
    if limit < 1:
        raise ValueError("commit page limit must be at least one")
    if offset < 0:
        raise ValueError("commit page offset must not be negative")


def _require_sha(value: str) -> str:
    """H9: range ends reach `git log` argv; only a hex commit id may get there."""
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise ValueError(f"{value!r} is not a commit SHA")
    return value


class GitReader:
    """Reads one repository for one run.

    The listed and pending commits of a pinned range are cached on the reader,
    and the pending list is not refreshed after a page is ingested. Build a new
    reader for every run (the daemon does); never keep one across runs.
    """

    def __init__(self, repo_path: str) -> None:
        import git
        self._repo = git.Repo(repo_path)

    def head_sha(self) -> str:
        """The commit HEAD points at now; a run pins its range to it."""
        return self._repo.git.rev_parse("--verify", "HEAD^{commit}").strip()

    def has_commit(self, sha: str) -> bool:
        """Whether ``sha`` names a commit in this repository's object database.

        Any git failure counts as missing, a transient one included: the caller then
        lists the whole history once, which costs time but never skips a commit.
        """
        import git

        try:
            self._repo.git.cat_file("-e", f"{_require_sha(sha)}^{{commit}}")
        except git.GitCommandError:
            return False
        return True

    def list_range(self, since_sha: str | None, until_sha: str) -> list[str]:
        """Every commit in ``since_sha..until_sha``, oldest first, parents before children.

        Re-listing the whole range for every page made a backlog quadratic in its
        length (review R1/L1); the listing is cached per pinned range instead.
        """
        end = _require_sha(until_sha)
        start = _require_sha(since_sha) if since_sha else None
        # A range that ends at a fixed sha never changes, so one listing per reader
        # serves every page of a run (and every page of a replay).
        cache: dict[tuple[str | None, str], list[str]] = self.__dict__.setdefault("_listed_ranges", {})
        key = (start, end)
        if key not in cache:
            revision_range = f"{start}..{end}" if start else end
            cache[key] = self._repo.git.rev_list(
                "--reverse", "--topo-order", "--end-of-options", revision_range
            ).split()
        return cache[key]

    def read_commits(self, shas: list[str]) -> list[CommitRecord]:
        """Read exactly ``shas``, in that order, in argv-sized chunks.

        Refuses a log that does not return every requested commit: paging counts
        what was listed, so a dropped or invented record must fail, not shift a page.
        """
        commits: list[CommitRecord] = []
        size = _log_chunk(shas) if shas else 1
        for start in range(0, len(shas), size):
            chunk = shas[start : start + size]
            raw = self._repo.git.log(
                "-z", "--no-walk=unsorted", f"--format={_LOG_FORMAT}", "--name-only", "--end-of-options", *chunk
            )
            commits.extend(self._parse_log(raw, chunk))
        return commits

    def commits_since(
        self,
        since_sha: str | None = None,
        limit: int = 100,
        *,
        until_sha: str | None = None,
        offset: int = 0,
        known: Callable[[list[str]], Collection[str]] | None = None,
    ) -> list[CommitRecord]:
        """One page of ``since_sha..until_sha`` (``HEAD`` when ``until_sha`` is None),
        oldest first with every parent before its children.

        P2: ``git log --max-count`` is newest first, so a backlog larger than
        ``limit`` returned only its newest commits and the cursor then skipped the
        rest for good. Pages are cut from the oldest end. A caller reading many
        pages should list the range once (``list_range``) and read slices.

        R10: ``known`` returns which of the listed commits are already ingested.
        They are dropped before paging, so ``offset`` and ``limit`` count only
        pending commits. It is asked once per pinned range: asking again after a
        page was ingested would shrink the list under the offset and skip commits.
        A subsequence of a parents-first order is still parents first.
        """
        _check_page(limit, offset)
        if since_sha is not None:
            _require_sha(since_sha)  # H9: before any git call
        until = until_sha if until_sha is not None else self.head_sha()
        listed = self.list_range(since_sha, until)
        if known is not None:
            listed = self._pending(since_sha, until, listed, known)
        return self.read_commits(listed[offset : offset + limit])

    def _pending(
        self,
        since_sha: str | None,
        until_sha: str,
        listed: list[str],
        known: Callable[[list[str]], Collection[str]],
    ) -> list[str]:
        cache: dict[tuple[str | None, str], list[str]] = self.__dict__.setdefault("_pending_ranges", {})
        key = (since_sha, until_sha)
        if key not in cache:
            done = set(known(listed)) if listed else set()
            cache[key] = [sha for sha in listed if sha not in done]
        return cache[key]

    def pending_count(
        self,
        since_sha: str | None,
        until_sha: str,
        known: Callable[[list[str]], Collection[str]],
    ) -> int:
        """How many commits of the pinned range were pending when the run listed it.

        The same list ``commits_since`` pages through (asked once per range), so a
        caller can tell how many are left after the pages it has read.
        """
        return len(self._pending(since_sha, until_sha, self.list_range(since_sha, until_sha), known))

    def commits_between(
        self,
        *,
        start_exclusive_sha: str,
        end_inclusive_sha: str,
        limit: int,
        offset: int = 0,
    ) -> list[CommitRecord]:
        """One page of an explicit replay range, oldest first, never following ``HEAD``.

        M1: this read ``git log --max-count=<limit>`` newest first, so a replay
        of a longer range ingested only its newest commits.
        """
        if not start_exclusive_sha.strip() or not end_inclusive_sha.strip():
            raise ValueError("replay range SHA values must not be empty")
        _check_page(limit, offset)
        listed = self.list_range(start_exclusive_sha, end_inclusive_sha)
        return self.read_commits(listed[offset : offset + limit])

    def _parse_log(self, raw: str, shas: list[str]) -> list[CommitRecord]:
        """Parse one ``-z`` log of exactly ``shas``, anchoring each record on its sha."""
        tokens = raw.split("\0")
        commits: list[CommitRecord] = []
        position = 0
        for index, sha in enumerate(shas):
            while position < len(tokens) and tokens[position] == "":
                position += 1
            if position + 3 >= len(tokens) or tokens[position] != sha:
                raise ValueError(f"git log did not return requested commit {sha}")
            author, committed_at, message = tokens[position + 1 : position + 4]
            position += 4
            following = shas[index + 1] if index + 1 < len(shas) else None
            files: list[str] = []
            while position < len(tokens) and tokens[position] != following:
                path = tokens[position]
                if not files and path.startswith("\n"):
                    path = path[1:]
                if path:
                    files.append(path)
                position += 1
            commits.append(
                CommitRecord(
                    sha=sha,
                    author=author,
                    committed_at=committed_at,
                    message=message,
                    files_changed=files,
                )
            )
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
