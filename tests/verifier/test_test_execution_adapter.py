from __future__ import annotations

import subprocess

import pytest


def test_execute_test_command_captures_lossless_success_output() -> None:
    from chips.verifier.test_execution import TestCommand, execute_test_command

    captured: dict[str, object] = {}

    def runner(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(
            args[0], 0, stdout="1 passed\n", stderr=""
        )

    observation = execute_test_command(
        TestCommand(check_id="test:focused", command=("pytest", "-q")),
        runner=runner,
    )

    assert captured["args"] == (("pytest", "-q"),)
    assert captured["kwargs"] == {
        "capture_output": True,
        "check": False,
        "text": True,
        "timeout": 60.0,
    }
    assert observation.exit_code == 0
    assert observation.payload["stdout"] == "1 passed\n"
    assert observation.payload["timed_out"] is False
    assert observation.check().status == "passed"
    assert observation.check().source_artifact_ids == (observation.artifact_id,)


def test_execute_test_command_marks_timeout_unavailable_and_preserves_output() -> None:
    from chips.verifier.test_execution import TestCommand, execute_test_command

    def runner(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(
            cmd=("pytest", "-q"), timeout=1.0, output="partial", stderr="slow"
        )

    observation = execute_test_command(
        TestCommand(check_id="test:focused", command=("pytest", "-q"), timeout_seconds=1),
        runner=runner,
    )

    assert observation.exit_code is None
    assert observation.payload["timed_out"] is True
    assert observation.payload["stdout"] == "partial"
    assert observation.payload["stderr"] == "slow"
    assert observation.check().status == "unavailable"


def test_execute_test_command_marks_runner_os_error_unavailable_and_preserves_diagnostic() -> None:
    from chips.verifier.test_execution import TestCommand, execute_test_command

    def runner(*_args, **_kwargs):
        raise FileNotFoundError(2, "No such file or directory", "pytest")

    observation = execute_test_command(
        TestCommand(check_id="test:missing-runner", command=("pytest", "-q")),
        runner=runner,
    )

    assert observation.exit_code is None
    assert observation.payload["stdout"] == ""
    assert observation.payload["stderr"] == "[Errno 2] No such file or directory: 'pytest'"
    assert observation.payload["timed_out"] is False
    assert observation.check().status == "unavailable"


def test_execute_test_command_marks_output_decode_error_unavailable() -> None:
    from chips.verifier.test_execution import TestCommand, execute_test_command

    def runner(*_args, **_kwargs):
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

    observation = execute_test_command(
        TestCommand(check_id="test:decode-error", command=("pytest", "-q")),
        runner=runner,
    )

    assert observation.exit_code is None
    assert observation.payload["stdout"] == ""
    assert "invalid start byte" in observation.payload["stderr"]
    assert observation.payload["timed_out"] is False
    assert observation.check().status == "unavailable"


def test_test_command_rejects_an_empty_argument_vector() -> None:
    from chips.verifier.test_execution import TestCommand

    with pytest.raises(ValueError, match="command"):
        TestCommand(check_id="test:focused", command=())
