from __future__ import annotations

from pathlib import Path
import subprocess
import sys


def test_mutation_runner_kills_all_file_signal_contract_mutants() -> None:
    repository = Path(__file__).resolve().parents[2]
    script = repository / "tests" / "evaluation" / "run_forward_file_signals_mutations.py"

    completed = subprocess.run(
        (sys.executable, str(script)),
        cwd=repository,
        capture_output=True,
        check=False,
        text=True,
        timeout=120,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "killed=4/4" in completed.stdout
