"""Resolve a session's cwd to the repository it worked in, saying how it was resolved.

``resolved_by`` is always set:
- ``git``: the cwd exists; ``git rev-parse --git-common-dir`` maps a worktree to
  its main repository.
- ``ancestor``: the cwd is gone (a deleted worktree), but its nearest surviving
  ancestor is inside a repository.
- ``unknown``: neither; the repo is left empty rather than guessed.
"""
from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path, PureWindowsPath


def _clean(cwd: str) -> str:
    return cwd.replace("\\\\?\\", "")


def _main_repo_name(directory: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(directory), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0 or not result.stdout.strip():
        return None
    common = Path(result.stdout.strip())
    # <repo>/.git for a normal checkout or worktree; a bare repo is its own dir.
    root = common.parent if common.name == ".git" else common
    return root.name or None


@lru_cache(maxsize=1024)
def resolve_repo(cwd: str | None) -> tuple[str | None, str]:
    if not cwd:
        return None, "unknown"
    path = Path(_clean(cwd))
    if path.is_dir():
        name = _main_repo_name(path)
        return (name, "git") if name else (None, "unknown")
    for ancestor in path.parents:
        if ancestor.is_dir():
            name = _main_repo_name(ancestor)
            return (name, "ancestor") if name else (None, "unknown")
    return None, "unknown"


def cwd_leaf(cwd: str | None) -> str | None:
    """The folder name only, kept for rows whose repo cannot be resolved."""
    if not cwd:
        return None
    return PureWindowsPath(_clean(cwd)).name or None
