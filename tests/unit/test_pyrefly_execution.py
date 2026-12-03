from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from chips.verifier.pyrefly_execution import PyreflyCommand, execute_pyrefly_check


def _write_pyrefly_output(arguments: tuple[str, ...], content: str) -> None:
    output_index = arguments.index("--output") + 1
    Path(arguments[output_index]).write_text(content, encoding="utf-8")


def test_execute_pyrefly_check_preserves_observed_diagnostics_without_temp_path() -> None:
    command = PyreflyCommand(check_id="pyrefly:auth", files=("src/auth.py",))

    def runner(arguments, **_kwargs):
        _write_pyrefly_output(
            arguments,
            '{"errors":[{"name":"bad-assignment","path":"src/auth.py"}]}',
        )
        return subprocess.CompletedProcess(arguments, 1, "warning text", "")

    observation = execute_pyrefly_check(command, runner=runner)

    assert observation.is_present is True
    payload = observation.payload["finding_payload"]
    assert payload["diagnostics"] == [
        {"name": "bad-assignment", "path": "src/auth.py"}
    ]
    assert payload["exit_code"] == 1
    assert payload["stdout"] == "warning text"
    assert "--output" not in payload["command"]
    assert "output_path" not in payload


def test_execute_pyrefly_check_marks_malformed_output_unavailable() -> None:
    command = PyreflyCommand(check_id="pyrefly:auth", files=("src/auth.py",))

    def runner(arguments, **_kwargs):
        _write_pyrefly_output(arguments, "not json")
        return subprocess.CompletedProcess(arguments, 1, "", "tool failed")

    observation = execute_pyrefly_check(command, runner=runner)

    assert observation.is_present is None
    payload = observation.payload["finding_payload"]
    assert payload["diagnostics"] is None
    assert payload["raw_diagnostics_json"] == "not json"


def test_execute_pyrefly_check_marks_timeout_unavailable() -> None:
    command = PyreflyCommand(check_id="pyrefly:auth", files=("src/auth.py",))

    def runner(arguments, **_kwargs):
        raise subprocess.TimeoutExpired(arguments, timeout=10, output="partial", stderr="late")

    observation = execute_pyrefly_check(command, runner=runner)

    assert observation.is_present is None
    payload = observation.payload["finding_payload"]
    assert payload["timed_out"] is True
    assert payload["stdout"] == "partial"
    assert payload["stderr"] == "late"


def test_pyrefly_command_rejects_blank_or_missing_files() -> None:
    with pytest.raises(ValueError, match="files"):
        PyreflyCommand(check_id="pyrefly:auth", files=())
    with pytest.raises(ValueError, match="blank"):
        PyreflyCommand(check_id="pyrefly:auth", files=("",))


def test_pyrefly_command_normalizes_project_relative_paths_for_stable_identity() -> None:
    command = PyreflyCommand(
        check_id="pyrefly:auth",
        files=("src\\auth.py",),
        config_path="config\\pyrefly.toml",
    )

    assert command.files == ("src/auth.py",)
    assert command.config_path == "config/pyrefly.toml"
    assert command.canonical_arguments()[-3:] == (
        "--config",
        "config/pyrefly.toml",
        "src/auth.py",
    )


@pytest.mark.parametrize("path", ("C:\\workspace\\auth.py", "../outside.py"))
def test_pyrefly_command_rejects_non_project_relative_source_paths(path: str) -> None:
    with pytest.raises(ValueError, match="project-relative"):
        PyreflyCommand(check_id="pyrefly:auth", files=(path,))
