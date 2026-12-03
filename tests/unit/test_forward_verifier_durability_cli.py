from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest

from chips.evaluation.forward_verifier_durability_cli import build_config, parse_args
from chips.evaluation.forward_verifier_durability_plan import VERIFIER_DURABILITY_TASK_ID


def test_durability_cli_builds_an_explicit_task_config(tmp_path: Path) -> None:
    args = parse_args(
        [
            "--repository", str(tmp_path / "repository"),
            "--repository-id", "21c77b12-5231-4153-a4cd-9b80ce8a7059",
            "--base-revision", "a" * 40,
            "--database-url", "postgresql://postgres@127.0.0.1/durability",
            "--baseline-worktree-root", str(tmp_path / "baselines"),
            "--arm-worktree-root", str(tmp_path / "arms"),
            "--evaluator-root", str(tmp_path / "evaluator"),
            "--evaluation-id", "durability-eval-1",
            "--dependency-lock-identity", "lock:abc",
            "--environment-identity", "e5:local",
            "--embedding-base-url", "http://localhost:38002",
            "--embedding-model", "intfloat/multilingual-e5-base",
            "--embedding-version", "1.0.0",
            "--embedding-dimensions", "768",
            "--embedding-api-style", "chips",
        ]
    )

    config = build_config(args)

    assert config.task.task_id == VERIFIER_DURABILITY_TASK_ID
    assert config.task.base_revision == "a" * 40
    assert config.reproducibility.harness_config == {"forward_task": "verifier-durability-v1"}


def test_durability_cli_help_identifies_the_durability_pilot(capsys) -> None:
    with pytest.raises(SystemExit):
        parse_args(["--help"])

    assert "durability adverse-events forward pilot" in capsys.readouterr().out


def test_durability_cli_module_entrypoint_emits_help() -> None:
    repository_root = Path(__file__).parents[2]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(repository_root / "src")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "chips.evaluation.forward_verifier_durability_cli",
            "--help",
        ],
        cwd=repository_root,
        env=environment,
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    assert "durability adverse-events forward pilot" in result.stdout
