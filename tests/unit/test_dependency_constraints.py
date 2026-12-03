from __future__ import annotations

import tomllib
from pathlib import Path


def test_fastmcp_pydantic_compatibility_floor_is_declared() -> None:
    pyproject = Path(__file__).parents[2] / "pyproject.toml"
    dependencies = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"][
        "dependencies"
    ]

    assert "mcp>=1.0,<2" in dependencies
    assert "pydantic>=2.11.0,<3" in dependencies


def test_optional_and_uv_dev_dependency_sets_are_identical() -> None:
    pyproject = Path(__file__).parents[2] / "pyproject.toml"
    parsed = tomllib.loads(pyproject.read_text(encoding="utf-8"))

    assert set(parsed["project"]["optional-dependencies"]["dev"]) == set(
        parsed["dependency-groups"]["dev"]
    )
