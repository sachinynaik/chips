from __future__ import annotations

import os
from pathlib import Path
import site

from chips.evaluation.forward_baseline_environment import baseline_child_environment


def test_child_environment_preserves_runtime_variables_but_rejects_ambient_chips_configuration(
    tmp_path: Path,
) -> None:
    result = baseline_child_environment(
        tmp_path / "baseline",
        {"CHIPS_EMBEDDING_PROVIDER": "e5", "PYTHONPATH": "explicit"},
        database_url="postgresql://evidence/chips",
        base_environment={
            "PATH": "runtime-path",
            "PYTHONPATH": "current-checkout",
            "CHIPS_DB_URL": "postgresql://ambient/production",
            "CHIPS_POLICY_FILE": "ambient-policy.yaml",
        },
    )

    assert result["PATH"] == "runtime-path"
    assert result["CHIPS_DB_URL"] == "postgresql://evidence/chips"
    assert result["CHIPS_EMBEDDING_PROVIDER"] == "e5"
    assert "CHIPS_POLICY_FILE" not in result
    assert result["PYTHONPATH"] == (
        f"{tmp_path / 'baseline' / 'src'}{os.pathsep}"
        f"{site.getusersitepackages()}{os.pathsep}explicit"
    )


def test_child_environment_can_exclude_user_site_for_frozen_interpreter(tmp_path: Path) -> None:
    result = baseline_child_environment(
        tmp_path / "baseline",
        {},
        database_url="postgresql://evidence/chips",
        base_environment={"PATH": "runtime-path"},
        include_user_site=False,
    )

    assert result["PYTHONPATH"] == str(tmp_path / "baseline" / "src")
