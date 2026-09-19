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
