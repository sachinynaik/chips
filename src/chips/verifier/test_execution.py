"""Lossless adapter for an observed local test-command execution."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import hashlib
import json
import subprocess
from typing import Any, Protocol

from chips.process_tree import run_killing_tree
from chips.verifier.adapters import check_test_execution
from chips.verifier.observed_payload import freeze_json_payload


@dataclass(frozen=True)
class TestCommand:
    """A shell-free, bounded local test command."""

    check_id: str
    command: tuple[str, ...]
    timeout_seconds: float = 60.0

    def __post_init__(self) -> None:
        if not self.check_id:
            raise ValueError("check_id is required")
        if not self.command or any(not value for value in self.command):
            raise ValueError("command must be a non-empty argument vector")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")


@dataclass(frozen=True)
class TestExecutionObservation:
    check_id: str
    exit_code: int | None
    payload: dict[str, Any]
    artifact_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not self.check_id:
            raise ValueError("check_id is required")
        if self.exit_code is not None and type(self.exit_code) is not int:
            raise ValueError("exit_code must be an integer or None")
        frozen_payload = freeze_json_payload(self.payload)
        if frozen_payload.get("exit_code") != self.exit_code:
            raise ValueError("payload exit_code must match observed exit_code")
        encoded = json.dumps(frozen_payload, sort_keys=True, separators=(",", ":"))
        object.__setattr__(self, "payload", frozen_payload)
        object.__setattr__(
            self,
            "artifact_id",
            f"test:{hashlib.sha256(encoded.encode()).hexdigest()}",
        )

    @property
    def source_kind(self) -> str:
        return "test_execution"

    def check(self):
        return check_test_execution(
            check_id=self.check_id,
            source_artifact_ids=(self.artifact_id,),
            exit_code=self.exit_code,
        )


CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


class VerificationArtifactWriter(Protocol):
    def capture(
        self,
        tenant_id: str,
        artifact_id: str,
        source_kind: str,
        payload: dict[str, Any],
    ) -> bool: ...


def execute_test_command(
    command: TestCommand,
    *,
    runner: CommandRunner = run_killing_tree,
) -> TestExecutionObservation:
    """Execute one argument-vector command and retain its complete observed output."""
    try:
        completed = runner(
            command.command,
            capture_output=True,
            check=False,
            text=True,
            timeout=command.timeout_seconds,
        )
        exit_code: int | None = completed.returncode
        stdout = completed.stdout
        stderr = completed.stderr
        timed_out = False
    except subprocess.TimeoutExpired as error:
        exit_code = None
        stdout = _as_text(error.output)
        stderr = _as_text(error.stderr)
        timed_out = True
    except (OSError, UnicodeError) as error:
        # The command never produced an observed test result. Preserve the
        # platform diagnostic and let the adapter report explicit unavailability.
        exit_code = None
        stdout = ""
        stderr = str(error)
        timed_out = False

    payload = {
        "command": list(command.command),
        "exit_code": exit_code,
        "stderr": stderr,
        "stdout": stdout,
        "timed_out": timed_out,
    }
    return TestExecutionObservation(
        check_id=command.check_id,
        exit_code=exit_code,
        payload=payload,
    )


def persist_test_execution_observation(
    repository: VerificationArtifactWriter,
    *,
    tenant_id: str,
    observation: TestExecutionObservation,
) -> bool:
    """Persist the complete observed command result as immutable external evidence."""
    return repository.capture(
        tenant_id,
        observation.artifact_id,
        observation.source_kind,
        observation.payload,
    )


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    return value.decode(errors="replace") if isinstance(value, bytes) else value
