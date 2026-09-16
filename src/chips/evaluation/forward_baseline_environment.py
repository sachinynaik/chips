"""Environment isolation for subprocesses executed from a frozen baseline."""

from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path
import site


def baseline_child_environment(
    worktree: Path,
    environment: Mapping[str, str],
    *,
    database_url: str,
    base_environment: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Bind a baseline child to its source tree and task-scoped evidence database."""
    inherited_environment = os.environ if base_environment is None else base_environment
    child_environment = {
        key: value
        for key, value in inherited_environment.items()
        if not key.upper().startswith("CHIPS_") and key.upper() != "PYTHONPATH"
    }
    source_path = str(worktree / "src")
    existing_pythonpath = environment.get("PYTHONPATH", "")
    # The frozen checkout supplies CHIPS source; the evaluator supplies installed dependencies.
    pythonpath = os.pathsep.join(
        path for path in (source_path, site.getusersitepackages(), existing_pythonpath) if path
    )
    return {
        **child_environment,
        **environment,
        "CHIPS_DB_URL": database_url,
        "PYTHONPATH": pythonpath,
    }
