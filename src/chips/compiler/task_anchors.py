"""Deterministic current-source fallback for explicit task identifiers."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


_IDENTIFIER = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
_SOURCE_SUFFIXES = frozenset({".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".dart"})
_MAX_SOURCE_BYTES = 512 * 1024
_MAX_PATHS = 12
_CALLABLE_PREFIXES = (
    "build_",
    "create_",
    "describe_",
    "get_",
    "load_",
    "record_",
    "resolve_",
    "retrieve_",
    "update_",
)


@dataclass(frozen=True)
class TaskAnchorResolution:
    """Current-source files and symbols that explicitly match a task identifier."""

    paths: tuple[str, ...]
    symbol_names: tuple[str, ...]


def _explicit_identifiers(task: str) -> tuple[str, ...]:
    """Keep only code-shaped terms, in task order, without semantic inference."""
    identifiers: list[str] = []
    for identifier in _IDENTIFIER.findall(task):
        if "_" not in identifier and not _is_pascal_identifier(identifier):
            continue
        if identifier not in identifiers:
            identifiers.append(identifier)
    return tuple(identifiers)


def _is_camel_identifier(identifier: str) -> bool:
    return (
        identifier[:1].islower()
        and any(char.isupper() for char in identifier[1:])
    )


def task_words(task: str) -> tuple[str, ...]:
    """Every identifier-shaped task term, in task order (the weaker anchor tier)."""
    return tuple(dict.fromkeys(_IDENTIFIER.findall(task)))


def tiered_anchor_names(task: str) -> list[str]:
    """Code-shaped terms when the task has any, else every word (A2)."""
    return list(code_shaped_identifiers(task) or task_words(task))


def code_shaped_identifiers(task: str) -> tuple[str, ...]:
    """Task terms shaped like code (snake_case, PascalCase, camelCase), in task order.

    Plain words ("run", "main", "test") never qualify, so they cannot outrank a
    real symbol the task names. camelCase is included because TypeScript and
    Dart symbols use it.
    """
    identifiers: list[str] = []
    for identifier in _IDENTIFIER.findall(task):
        if (
            "_" not in identifier.strip("_")
            and not _is_pascal_identifier(identifier)
            and not _is_camel_identifier(identifier)
        ):
            continue
        if identifier not in identifiers:
            identifiers.append(identifier)
    return tuple(identifiers)


def _is_pascal_identifier(identifier: str) -> bool:
    return (
        identifier[:1].isupper()
        and any(char.isupper() for char in identifier[1:])
        and any(char.islower() for char in identifier[1:])
    )


def _identifier_priority(identifier: str) -> int:
    if _is_pascal_identifier(identifier) or identifier.startswith(_CALLABLE_PREFIXES):
        return 2
    return 1


def source_roots(repo_root: Path) -> tuple[str, ...]:
    """Roots to scan (3a): ``CHIPS_SOURCE_ROOTS`` if set, else ``src`` when present, else all."""
    configured = os.environ.get("CHIPS_SOURCE_ROOTS", "")
    roots = tuple(root.strip().strip("/") for root in configured.split(",") if root.strip())
    if roots:
        return roots
    return ("src",) if (repo_root / "src").is_dir() else ()


def _is_git_toplevel(path: Path) -> bool:
    try:
        top = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "--show-toplevel"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if top.returncode != 0 or not top.stdout.strip():
        return False
    try:
        return Path(top.stdout.strip()).resolve() == path.resolve()
    except OSError:
        return False


def source_files(repo_root: Path) -> list[Path]:
    """Source files under the roots, listed by git so ignored trees are never read (3b).

    Tracked and untracked-but-not-ignored files count (new work is often
    untracked). Outside a git repository, fall back to walking the roots.
    """
    roots = source_roots(repo_root)
    result = None
    # Only a repository's own top level may be listed by git: a folder nested
    # inside another repo (which may ignore it) would list nothing.
    if _is_git_toplevel(repo_root):
        try:
            result = subprocess.run(
                ["git", "-C", str(repo_root), "ls-files", "-z", "--cached", "--others",
                 "--exclude-standard", "--", *roots],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            result = None
    if result is not None and result.returncode == 0:
        names = sorted(set(result.stdout.decode("utf-8", errors="replace").split("\0")) - {""})
        return [
            repo_root / name for name in names
            if Path(name).suffix.lower() in _SOURCE_SUFFIXES
        ]
    walk_roots = [repo_root / root for root in roots] or [repo_root]
    return sorted(
        path for root in walk_roots if root.is_dir()
        for path in root.rglob("*")
        if path.suffix.lower() in _SOURCE_SUFFIXES
    )


def resolve_task_anchor_files(task: str, *, repo_root: Path) -> TaskAnchorResolution:
    """Resolve explicit task identifiers against bounded current source files.

    This is a governor fallback, not semantic retrieval. Only an exact textual
    occurrence in a current source file admits a path or symbol. Candidate
    files come from ``source_files`` (git-listed, never gitignored).
    """
    identifiers = _explicit_identifiers(task)
    if not identifiers:
        return TaskAnchorResolution(paths=(), symbol_names=())

    matches: list[tuple[str, tuple[str, ...]]] = []
    for path in source_files(repo_root):
        if not path.is_file():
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

    matches.sort(
        key=lambda match: (
            -sum(_identifier_priority(identifier) > 1 for identifier in match[1]),
            -sum(_identifier_priority(identifier) for identifier in match[1]),
            -len(match[1]),
            match[0],
        )
    )
    selected = matches[:_MAX_PATHS]
    resolved_names = tuple(
        identifier
        for identifier in identifiers
        if _identifier_priority(identifier) > 1
        and any(identifier in matched for _, matched in selected)
    )
    return TaskAnchorResolution(
        paths=tuple(path for path, _ in selected),
        symbol_names=resolved_names,
    )
