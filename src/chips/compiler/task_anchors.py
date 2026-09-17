"""Deterministic current-source fallback for explicit task identifiers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


_IDENTIFIER = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
_SOURCE_SUFFIXES = frozenset({".py", ".js", ".mjs", ".cjs", ".ts", ".tsx"})
_MAX_SOURCE_BYTES = 512 * 1024
_MAX_PATHS = 12


@dataclass(frozen=True)
class TaskAnchorResolution:
    """Current-source files and symbols that explicitly match a task identifier."""

    paths: tuple[str, ...]
    symbol_names: tuple[str, ...]


def _explicit_identifiers(task: str) -> tuple[str, ...]:
    """Keep only code-shaped terms, in task order, without semantic inference."""
    identifiers: list[str] = []
    for identifier in _IDENTIFIER.findall(task):
        if "_" not in identifier and not identifier[:1].isupper():
            continue
        if identifier not in identifiers:
            identifiers.append(identifier)
    return tuple(identifiers)


def resolve_task_anchor_files(task: str, *, repo_root: Path) -> TaskAnchorResolution:
    """Resolve explicit task identifiers against bounded current source files.

    This is a governor fallback, not semantic retrieval. Only an exact textual
    occurrence in the checked-out ``src/`` tree admits a path or symbol.
    """
    identifiers = _explicit_identifiers(task)
    source_root = repo_root / "src"
    if not identifiers or not source_root.is_dir():
        return TaskAnchorResolution(paths=(), symbol_names=())

    matches: list[tuple[str, tuple[str, ...]]] = []
    for path in sorted(source_root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in _SOURCE_SUFFIXES:
            continue
        try:
            if path.stat().st_size > _MAX_SOURCE_BYTES:
                continue
            source = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        matched = tuple(identifier for identifier in identifiers if identifier in source)
        if matched:
            matches.append((path.relative_to(repo_root).as_posix(), matched))

    matches.sort(key=lambda match: (-len(match[1]), match[0]))
    selected = matches[:_MAX_PATHS]
    resolved_names = tuple(
        identifier
        for identifier in identifiers
        if any(identifier in matched for _, matched in selected)
    )
    return TaskAnchorResolution(
        paths=tuple(path for path, _ in selected),
        symbol_names=resolved_names,
    )
