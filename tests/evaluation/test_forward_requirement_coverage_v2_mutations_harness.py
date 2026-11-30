"""Unit tests for evaluator mutation operators, independent of a candidate implementation."""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
import sys

import pytest


_SCRIPT = Path(__file__).with_name("run_forward_requirement_coverage_v2_mutations.py")
_SPEC = importlib.util.spec_from_file_location("requirement_coverage_mutations", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MODULE
_SPEC.loader.exec_module(_MODULE)


@pytest.mark.parametrize(
    ("mutation_name", "source"),
    [
        ("uncovered-promoted", 'status = "uncovered"'),
        (
            "requirement-id-from-position",
            'item = {"requirement_id": position}',
        ),
        (
            "cross-brief-citation",
            'item = {"evidence_ids": ids}',
        ),
        (
            "snapshot-coverage-omission",
            'payload = {"requirement_coverage": coverage, "brief_id": brief_id}',
        ),
        (
            "mcp-coverage-omission",
            'payload = {"requirement_coverage": coverage, "brief_id": brief_id}',
        ),
    ],
)
def test_each_targeted_mutation_changes_its_declared_public_contract(
    mutation_name: str,
    source: str,
) -> None:
    mutation = next(item for item in _MODULE.MUTATIONS if item.name == mutation_name)
    transformer = _MODULE._MutationTransformer(mutation)

    mutated = transformer.visit(ast.parse(source))
    assert transformer.changed is True
    expression = ast.fix_missing_locations(mutated).body[0]
    assert isinstance(expression, ast.Assign)
    if mutation_name == "uncovered-promoted":
        assert isinstance(expression.value, ast.Constant)
        assert expression.value.value == "covered"
    else:
        assert isinstance(expression.value, ast.Dict)
        fields = {
            key.value: value
            for key, value in zip(expression.value.keys, expression.value.values, strict=True)
            if isinstance(key, ast.Constant)
        }
        if mutation_name == "requirement-id-from-position":
            assert isinstance(fields["requirement_id"], ast.Constant)
            assert fields["requirement_id"].value == "mutant-id"
        elif mutation_name == "cross-brief-citation":
            assert isinstance(fields["evidence_ids"], ast.List)
            assert [item.value for item in fields["evidence_ids"].elts] == ["mem:cross-brief"]
        else:
            assert "requirement_coverage" not in fields


@pytest.mark.parametrize(
    ("mutation_name", "source", "keyword", "expected"),
    [
        (
            "requirement-id-from-position",
            "RequirementCoverage(requirement_id=identifier)",
            "requirement_id",
            "mutant-id",
        ),
        (
            "cross-brief-citation",
            "RequirementCoverage(evidence_ids=ids)",
            "evidence_ids",
            "mem:cross-brief",
        ),
    ],
)
def test_mutations_apply_to_constructor_keyword_arguments(
    mutation_name: str,
    source: str,
    keyword: str,
    expected: str,
) -> None:
    mutation = next(item for item in _MODULE.MUTATIONS if item.name == mutation_name)
    transformer = _MODULE._MutationTransformer(mutation)

    mutated = transformer.visit(ast.parse(source))

    assert transformer.changed is True
    expression = ast.fix_missing_locations(mutated).body[0]
    assert isinstance(expression, ast.Expr)
    assert isinstance(expression.value, ast.Call)
    value = next(item.value for item in expression.value.keywords if item.arg == keyword)
    if keyword == "requirement_id":
        assert isinstance(value, ast.Constant)
        assert value.value == expected
    else:
        assert isinstance(value, ast.List)
        assert [item.value for item in value.elts if isinstance(item, ast.Constant)] == [expected]


# ── E4: unmutated control first; only property failures kill ───────────────

def test_main_refuses_when_the_unmutated_property_fails(monkeypatch, tmp_path: Path) -> None:
    import subprocess

    monkeypatch.setattr(
        _MODULE, "_run_property",
        lambda worktree: subprocess.CompletedProcess([], 2, stdout="", stderr="KeyError: 'CHIPS_DB_URL'"),
    )
    monkeypatch.setattr(sys, "argv", ["harness", str(tmp_path)])
    with pytest.raises(AssertionError, match="unmutated"):
        _MODULE.main()


@pytest.mark.parametrize(
    "returncode,output,killed",
    [
        (1, "1 failed, 3 passed in 0.2s", True),
        (1, "E   AssertionError: lost requirement", True),
        (1, "ImportError: cannot import name 'x'", False),
        (2, "ERROR: usage", False),
        (0, "4 passed", False),
    ],
)
def test_only_property_failures_count_as_kills(returncode, output, killed) -> None:
    import subprocess

    completed = subprocess.CompletedProcess([], returncode, stdout=output, stderr="")
    assert _MODULE._is_property_failure(completed) is killed
