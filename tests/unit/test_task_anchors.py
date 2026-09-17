from __future__ import annotations

from chips.compiler.task_anchors import resolve_task_anchor_files


def test_resolver_returns_current_source_files_for_explicit_code_identifiers(tmp_path) -> None:
    source = tmp_path / "src" / "chips" / "mcp"
    source.mkdir(parents=True, exist_ok=True)
    health = source / "health.py"
    health.write_text(
        "def get_harvester_health():\n    return ReplayCheckpointRepository()\n",
        encoding="utf-8",
    )
    unrelated = source / "unrelated.py"
    unrelated.write_text("def another_function():\n    return None\n", encoding="utf-8")

    resolution = resolve_task_anchor_files(
        "Extend get_harvester_health using ReplayCheckpointRepository.",
        repo_root=tmp_path,
    )

    assert resolution.paths == ("src/chips/mcp/health.py",)
    assert resolution.symbol_names == (
        "get_harvester_health",
        "ReplayCheckpointRepository",
    )


def test_resolver_ignores_generic_words_and_absent_identifiers(tmp_path) -> None:
    source = tmp_path / "src"
    source.mkdir(exist_ok=True)
    (source / "health.py").write_text("def inspect():\n    return None\n", encoding="utf-8")

    resolution = resolve_task_anchor_files(
        "Expose useful health information for operators and NeverDeclaredSymbol.",
        repo_root=tmp_path,
    )

    assert resolution.paths == ()
    assert resolution.symbol_names == ()
