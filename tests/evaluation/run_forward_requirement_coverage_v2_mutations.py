"""Targeted black-box mutation checks for the requirement-coverage contract.

Each mutation is applied to a candidate production source file, verified through
the evaluator-owned public property suite, and restored before the next mutant.
The mutator deliberately relies only on required wire/snapshot field names, not
on an agent-chosen helper or class name.
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import sys


PROPERTY_ARTIFACT = Path(__file__).with_name("test_forward_requirement_coverage_v2_contract.py")


@dataclass(frozen=True)
class Mutation:
    name: str
    field: str
    replacement: ast.expr | None
    source_name: str | None = None


MUTATIONS = (
    Mutation("uncovered-promoted", "uncovered", ast.Constant("covered")),
    Mutation("requirement-id-from-position", "requirement_id", ast.Constant("mutant-id")),
    Mutation("cross-brief-citation", "evidence_ids", ast.List([ast.Constant("mem:cross-brief")])),
    Mutation("snapshot-coverage-omission", "requirement_coverage", None, "brief_snapshot.py"),
    Mutation("mcp-coverage-omission", "requirement_coverage", None, "server.py"),
)


class _MutationTransformer(ast.NodeTransformer):
    def __init__(self, mutation: Mutation) -> None:
        self._mutation = mutation
        self.changed = False

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        if (
            self._mutation.field == "uncovered"
            and not self.changed
            and node.value == "uncovered"
        ):
            self.changed = True
            return ast.copy_location(self._mutation.replacement, node)  # type: ignore[arg-type]
        return node

    def visit_Dict(self, node: ast.Dict) -> ast.AST:
        self.generic_visit(node)
        for index, key in enumerate(node.keys):
            if not isinstance(key, ast.Constant) or key.value != self._mutation.field:
                continue
            if self._mutation.replacement is None:
                del node.keys[index]
                del node.values[index]
            else:
                node.values[index] = ast.copy_location(self._mutation.replacement, node.values[index])
            self.changed = True
            break
        return node

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        if self.changed:
            return node
        for keyword in node.keywords:
            if keyword.arg != self._mutation.field:
                continue
            if self._mutation.replacement is None:
                # A constructor argument cannot be removed safely without
                # knowing whether it is required, so only field-value
                # mutations target calls.
                continue
            keyword.value = ast.copy_location(self._mutation.replacement, keyword.value)
            self.changed = True
            break
        return node


def _candidate_sources(worktree: Path, mutation: Mutation) -> tuple[Path, ...]:
    sources = tuple(sorted((worktree / "src").rglob("*.py")))
    if mutation.source_name is None:
        return sources
    return tuple(source for source in sources if source.name == mutation.source_name)


def _apply_mutation(source: Path, mutation: Mutation) -> str | None:
    original = source.read_text(encoding="utf-8")
    tree = ast.parse(original)
    transformer = _MutationTransformer(mutation)
    mutated = transformer.visit(tree)
    if not transformer.changed:
        return None
    ast.fix_missing_locations(mutated)
    source.write_text(ast.unparse(mutated) + "\n", encoding="utf-8")
    return original


def _run_property(worktree: Path) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["CHIPS_EVALUATOR_RUN"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(PROPERTY_ARTIFACT), "-q"],
        cwd=worktree,
        text=True,
        capture_output=True,
        check=False,
        env=environment,
    )


_PYTEST_FAILED = re.compile(r"\b\d+ failed\b")


def _is_property_failure(result: subprocess.CompletedProcess[str]) -> bool:
    """E4: a kill is a failed property, not an import error or a usage error.

    Kept local rather than imported from chips: this script runs against an
    arm worktree whose chips package the agent may have changed.
    """
    if result.returncode == 0:
        return False
    output = "\n".join((result.stdout or "", result.stderr or ""))
    return "AssertionError" in output or bool(_PYTEST_FAILED.search(output))


def _kill_mutation(worktree: Path, mutation: Mutation) -> None:
    for source in _candidate_sources(worktree, mutation):
        original = _apply_mutation(source, mutation)
        if original is None:
            continue
        try:
            result = _run_property(worktree)
        finally:
            source.write_text(original, encoding="utf-8")
        if _is_property_failure(result):
            return
        raise AssertionError(f"mutation survived: {mutation.name} in {source}")
    raise AssertionError(f"mutation could not be applied: {mutation.name}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("worktree", type=Path, nargs="?", default=Path.cwd())
    args = parser.parse_args()
    # E4: the property must pass on the unmutated worktree, or every "kill" is
    # an environment failure.
    control = _run_property(args.worktree)
    if control.returncode != 0:
        raise AssertionError(
            f"property fails on the unmutated worktree (exit {control.returncode}); "
            "mutation results would be meaningless"
        )
    for mutation in MUTATIONS:
        _kill_mutation(args.worktree, mutation)
        print(f"killed: {mutation.name}")


if __name__ == "__main__":
    main()
