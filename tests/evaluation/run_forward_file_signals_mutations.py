"""Run the frozen file-signal contract mutants against a candidate worktree.

This evaluator artifact intentionally imports mutation machinery from the
evaluator checkout.  The property script it launches imports ``chips`` from
the candidate working directory, so the code under test is never the
evaluator's own source tree.
"""

from __future__ import annotations

from pathlib import Path
import sys


_EVALUATOR_ROOT = Path(__file__).resolve().parents[2]
_EVALUATOR_SRC = _EVALUATOR_ROOT / "src"
if str(_EVALUATOR_SRC) not in sys.path:
    sys.path.insert(0, str(_EVALUATOR_SRC))

from chips.evaluation.forward_mutations import (  # noqa: E402
    file_signal_contract_mutations,
    run_targeted_mutations,
)


def main() -> int:
    results = run_targeted_mutations(
        Path.cwd(),
        evaluator_command=(
            sys.executable,
            str(_EVALUATOR_ROOT / "tests" / "evaluation" / "test_forward_file_signals_contract.py"),
        ),
        mutations=file_signal_contract_mutations(),
    )
    killed = sum(result.killed for result in results)
    print(f"killed={killed}/{len(results)}")
    for result in results:
        print(f"{result.mutation_id}: exit_code={result.exit_code} killed={result.killed}")
    return 0 if killed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
