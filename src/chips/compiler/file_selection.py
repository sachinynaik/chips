"""Lossless, deterministic selection of repository files for high-level tasks."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from uuid import UUID


class FileSelectionOrigin(str, Enum):
    """Authority behind a brief's selected file paths."""

    EXPLICIT = "explicit"
    INFERRED = "inferred"
    NONE = "none"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class SelectedFile:
    """One selected path and the raw commit sources that justified it."""

    path: str
    source_commit_ids: tuple[str, ...]


@dataclass(frozen=True)
class FileSelection:
    """Immutable audit record for the paths supplied to downstream retrieval."""

    origin: FileSelectionOrigin
    repository_id: UUID | None
    candidate_limit: int | None
    items: tuple[SelectedFile, ...]
    rejected_candidate_count: int = 0


def is_admissible_repository_path(path: str) -> bool:
    """Accept only literal repository-relative POSIX paths.

    The function intentionally validates rather than normalizes: rewriting a
    corrupt historical path would create evidence that did not exist in Git.
    """
    if not path or "\\" in path or "\x00" in path or path.startswith("/"):
        return False
    if len(path) >= 2 and path[0].isalpha() and path[1] == ":":
        return False
    # Split the literal string: PurePosixPath folds "./", "//" and a trailing
    # "/" away, which would admit a path that is not the one Git recorded (F7).
    return all(segment not in ("", ".", "..") for segment in path.split("/"))


def explicit_file_selection(
    paths: Sequence[str],
    *,
    repository_id: UUID | None,
    source_commit_ids: tuple[str, ...] = (),
) -> FileSelection:
    """Validate and canonicalize caller paths before any retrieval consumes them."""
    if any(not source_id for source_id in source_commit_ids) or len(set(source_commit_ids)) != len(source_commit_ids):
        raise ValueError("source_commit_ids must contain unique nonblank values")
    selected_paths: list[str] = []
    seen: set[str] = set()
    for path in paths:
        if not is_admissible_repository_path(path):
            raise ValueError(f"invalid explicit repository path: {path!r}")
        if path in seen:
            continue
        seen.add(path)
        selected_paths.append(path)
    return FileSelection(
        origin=FileSelectionOrigin.EXPLICIT,
        repository_id=repository_id,
        candidate_limit=None,
        items=tuple(
            SelectedFile(path=path, source_commit_ids=source_commit_ids)
            for path in selected_paths
        ),
    )


def infer_file_selection(
    *,
    memories: Sequence[Mapping[str, object]],
    paths_by_source: Mapping[str, Sequence[str]],
    repository_id: UUID | None,
    limit: int,
) -> FileSelection:
    """Derive a bounded, source-linked selection from semantic memory order."""
    if limit < 1:
        raise ValueError("limit must be at least one")
    if repository_id is None:
        raise ValueError("repository_id is required for inferred selection")

    sources = _unique_sources(memories)
    if not sources:
        return FileSelection(
            origin=FileSelectionOrigin.NONE,
            repository_id=repository_id,
            candidate_limit=None,
            items=(),
        )

    selected_paths: list[str] = []
    sources_by_path: dict[str, list[str]] = {}
    rejected_paths: set[str] = set()
    for source in sources:
        for path in paths_by_source.get(source, ()):
            if not is_admissible_repository_path(path):
                rejected_paths.add(path)
                continue
            if path in sources_by_path:
                # A source can report the same path more than once; provenance
                # identifies the commit, not each duplicate raw observation.
                if source not in sources_by_path[path]:
                    sources_by_path[path].append(source)
                continue
            if len(selected_paths) == limit:
                # Keep scanning for additional sources of already-selected paths.
                # The cap applies to paths, never to their audit provenance.
                continue
            selected_paths.append(path)
            sources_by_path[path] = [source]

    return _inferred_selection(
        repository_id,
        limit,
        selected_paths,
        sources_by_path,
        rejected_paths,
    )


def _unique_sources(memories: Sequence[Mapping[str, object]]) -> list[str]:
    sources: list[str] = []
    seen: set[str] = set()
    for memory in memories:
        source = memory.get("source")
        if not isinstance(source, str) or not source or source in seen:
            continue
        seen.add(source)
        sources.append(source)
    return sources


def _inferred_selection(
    repository_id: UUID,
    limit: int,
    selected_paths: list[str],
    sources_by_path: Mapping[str, list[str]],
    rejected_paths: set[str],
) -> FileSelection:
    return FileSelection(
        origin=FileSelectionOrigin.INFERRED,
        repository_id=repository_id,
        candidate_limit=limit,
        items=tuple(
            SelectedFile(path=path, source_commit_ids=tuple(sources_by_path[path]))
            for path in selected_paths
        ),
        rejected_candidate_count=len(rejected_paths),
    )
