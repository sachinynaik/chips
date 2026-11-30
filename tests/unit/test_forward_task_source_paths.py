"""E1 pre-registration rule: task source paths come from the task text, never the patch."""
from __future__ import annotations

import pytest

from chips.evaluation.forward import ForwardTask


def _task(task_text: str, source_paths: tuple[str, ...]) -> ForwardTask:
    return ForwardTask(
        task_id="source-paths",
        task_text=task_text,
        base_revision="c" * 40,
        acceptance_contract_artifact_id="contract:source-paths",
        task_kind="bugfix",
        source_refs=("contract:source-paths",),
        source_paths=source_paths,
    )


def test_source_path_named_in_task_text_is_accepted():
    task = _task("Fix the crash in src/app/router.py when the cache is empty.", ("src/app/router.py",))

    assert task.source_paths == ("src/app/router.py",)


def test_source_path_absent_from_task_text_is_rejected_as_possible_leakage():
    with pytest.raises(ValueError, match="task_text"):
        _task("Fix the crash when the cache is empty.", ("src/app/router.py",))


def test_backslash_path_in_task_text_matches_normalized_source_path():
    task = _task(r"Fix src\app\router.py", ("src/app/router.py",))

    assert task.source_paths == ("src/app/router.py",)
