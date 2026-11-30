"""Worktree-to-repo resolution for measurement rows: never a silent guess."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from chips.measure.repo import resolve_repo


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / uuid.uuid4().hex / "spacemate_demo"  # conftest tmp_path is reused
    root.mkdir(parents=True)
    _git("init", "-q", cwd=root)
    (root / "a.txt").write_text("a\n", encoding="utf-8")
    _git("add", "a.txt", cwd=root)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "a", cwd=root)
    return root


def test_live_worktree_resolves_to_its_main_repo(tmp_path):
    root = _repo(tmp_path)
    worktree = root / "worktrees" / "t"
    _git("worktree", "add", "-q", str(worktree), "-b", "feature", cwd=root)

    assert resolve_repo(str(worktree)) == ("spacemate_demo", "git")
    assert resolve_repo(str(root)) == ("spacemate_demo", "git")


def test_deleted_worktree_inside_a_live_repo_resolves_by_ancestor(tmp_path):
    root = _repo(tmp_path)
    worktree = root / "worktrees" / "gone"
    _git("worktree", "add", "-q", str(worktree), "-b", "gone", cwd=root)
    shutil.rmtree(worktree)

    assert resolve_repo(str(worktree)) == ("spacemate_demo", "ancestor")


def test_non_repo_cwd_is_unknown_not_guessed():
    # tmp_path sits inside this repository, so use the system temp directory.
    with tempfile.TemporaryDirectory() as outside:
        plain = Path(outside) / "notes"
        plain.mkdir()

        assert resolve_repo(str(plain)) == (None, "unknown")
    assert resolve_repo(None) == (None, "unknown")
