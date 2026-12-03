"""3a/3b: anchor scanning works on repos without src/, covers Dart, and stays tracked-only."""
from __future__ import annotations

import subprocess
import uuid
from pathlib import Path

from chips.compiler.task_anchors import resolve_task_anchor_files


def _repo(tmp_path: Path, files: dict[str, str], *, ignored: dict[str, str] | None = None) -> Path:
    root = tmp_path / uuid.uuid4().hex  # conftest tmp_path is reused per test name
    for rel, text in {**files, **(ignored or {})}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (root / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    return root


def test_repo_without_src_resolves_python_and_dart_anchors(tmp_path, monkeypatch):
    monkeypatch.delenv("CHIPS_SOURCE_ROOTS", raising=False)
    root = _repo(tmp_path, {
        "apps/api/router.py": "def route_intent(x):\n    return x\n",
        "apps/mobile/lib/chat_view.dart": "class ChatView {}\n",
    })

    resolution = resolve_task_anchor_files("fix route_intent and ChatView", repo_root=root)

    assert set(resolution.paths) == {"apps/api/router.py", "apps/mobile/lib/chat_view.dart"}


def test_gitignored_files_are_never_scanned(tmp_path, monkeypatch):
    monkeypatch.delenv("CHIPS_SOURCE_ROOTS", raising=False)
    root = _repo(
        tmp_path,
        {"apps/api/router.py": "def route_intent(x):\n    return x\n"},
        ignored={"node_modules/pkg/index.js": "function route_intent() {}\n"},
    )

    resolution = resolve_task_anchor_files("fix route_intent", repo_root=root)

    assert resolution.paths == ("apps/api/router.py",)


def test_configured_source_roots_restrict_the_scan(tmp_path, monkeypatch):
    root = _repo(tmp_path, {
        "apps/api/router.py": "def route_intent(x):\n    return x\n",
        "tools/scratch.py": "route_intent = None\n",
    })
    monkeypatch.setenv("CHIPS_SOURCE_ROOTS", "apps")

    resolution = resolve_task_anchor_files("fix route_intent", repo_root=root)

    assert resolution.paths == ("apps/api/router.py",)


def test_repo_with_src_keeps_src_only_default(tmp_path, monkeypatch):
    monkeypatch.delenv("CHIPS_SOURCE_ROOTS", raising=False)
    root = _repo(tmp_path, {
        "src/pkg/core.py": "def route_intent(x):\n    return x\n",
        "tests/test_core.py": "from pkg.core import route_intent\n",
    })

    resolution = resolve_task_anchor_files("fix route_intent", repo_root=root)

    assert resolution.paths == ("src/pkg/core.py",)


def test_a_folder_inside_another_repo_is_walked_not_listed_by_the_outer_repo(tmp_path):
    """Push-gate regression (2026-11-30): repo_root nested in a git repo that ignores it.

    git ls-files from the outer repository listed nothing, so every anchor was
    lost. Only a repository's own top level may be listed by git.
    """
    outer = tmp_path / uuid.uuid4().hex
    outer.mkdir(parents=True)
    (outer / ".gitignore").write_text("scratch/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(outer)], check=True)
    project = outer / "scratch" / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "health.py").write_text("def get_harvester_health():\n    return 1\n", encoding="utf-8")

    resolution = resolve_task_anchor_files("Fix get_harvester_health.", repo_root=project)

    assert resolution.paths == ("src/health.py",)
