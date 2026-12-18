"""Lossless, fail-closed observations from the local Pyrefly CLI."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import subprocess
from tempfile import TemporaryDirectory
from typing import Any

from chips.process_tree import run_killing_tree
from chips.verifier.static_finding_observation import StaticFindingObservation

CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class PyreflyCommand:
    """A bounded Pyrefly invocation with a stable artifact identity."""

    check_id: str
    files: tuple[str, ...]
    executable: str = "pyrefly"
    config_path: str | None = None
    timeout_seconds: float = 60.0

    def __post_init__(self) -> None:
        if not self.check_id.strip():
            raise ValueError("check_id must not be blank")
        if not self.executable.strip():
            raise ValueError("executable must not be blank")
        if not self.files:
            raise ValueError("files must not be empty")
        if any(not isinstance(path, str) or not path.strip() for path in self.files):
            raise ValueError("files must not contain blank values")
        if self.config_path is not None and (
            not isinstance(self.config_path, str) or not self.config_path.strip()
        ):
            raise ValueError("config_path must not be blank")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        object.__setattr__(
            self,
            "files",
            tuple(_normalize_project_relative_path(path, field="files") for path in self.files),
        )
        if self.config_path is not None:
            object.__setattr__(
                self,
                "config_path",
                _normalize_project_relative_path(self.config_path, field="config_path"),
            )

    def canonical_arguments(self) -> tuple[str, ...]:
        """Return replayable arguments excluding the ephemeral output path."""
        arguments = (
            self.executable,
            "check",
            "--output-format",
            "json",
            "--summary",
            "none",
            "--progress-bar",
            "no",
        )
        if self.config_path is not None:
            arguments += ("--config", self.config_path)
        return arguments + self.files

    def invocation_arguments(self, output_path: Path) -> tuple[str, ...]:
        """Insert Pyrefly's required transient output file before source files."""
        arguments = list(self.canonical_arguments())
        files_index = len(arguments) - len(self.files)
        return tuple(arguments[:files_index] + ["--output", str(output_path)] + arguments[files_index:])


def execute_pyrefly_check(
    command: PyreflyCommand,
    *,
    runner: CommandRunner = run_killing_tree,
) -> StaticFindingObservation:
    """Run Pyrefly once and return only observed, parseable diagnostics."""
    exit_code: int | None = None
    stdout = ""
    stderr = ""
    timed_out = False
    raw_diagnostics_json: str | None = None

    try:
        with TemporaryDirectory(prefix="chips_pyrefly_") as temporary_directory:
            output_path = Path(temporary_directory) / "diagnostics.json"
            invocation = command.invocation_arguments(output_path)
            completed = runner(
                invocation,
                capture_output=True,
                check=False,
                text=True,
                timeout=command.timeout_seconds,
            )
            exit_code = completed.returncode
            stdout = completed.stdout
            stderr = completed.stderr
            if output_path.exists():
                raw_diagnostics_json = output_path.read_text(encoding="utf-8")
    except subprocess.TimeoutExpired as error:
        stdout = _as_text(error.output)
        stderr = _as_text(error.stderr)
        timed_out = True
    except (OSError, UnicodeError) as error:
        stderr = str(error)

    diagnostics = _parse_diagnostics(raw_diagnostics_json)
    is_present = _observed_presence(exit_code, diagnostics, timed_out)
    return StaticFindingObservation(
        check_id=command.check_id,
        is_present=is_present,
        payload={
            "command": list(command.canonical_arguments()),
            "diagnostics": diagnostics,
            "exit_code": exit_code,
            "raw_diagnostics_json": raw_diagnostics_json,
            "stderr": stderr,
            "stdout": stdout,
            "timed_out": timed_out,
        },
    )


def _parse_diagnostics(raw_diagnostics_json: str | None) -> list[dict[str, Any]] | None:
    if raw_diagnostics_json is None:
        return None
    try:
        payload = json.loads(raw_diagnostics_json)
    except json.JSONDecodeError:
        return None
    errors = payload.get("errors") if isinstance(payload, dict) else None
    if not isinstance(errors, list) or not all(isinstance(error, dict) for error in errors):
        return None
    return errors


def _observed_presence(
    exit_code: int | None,
    diagnostics: Sequence[dict[str, Any]] | None,
    timed_out: bool,
) -> bool | None:
    if timed_out or exit_code is None or diagnostics is None:
        return None
    if diagnostics:
        return True
    return False if exit_code == 0 else None


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _normalize_project_relative_path(value: str, *, field: str) -> str:
    """Keep evidence identities independent of host paths and separators."""
    candidate = value.replace("\\", "/")
    path = PurePosixPath(candidate)
    if PureWindowsPath(value).is_absolute() or path.is_absolute() or ".." in path.parts:
        raise ValueError(f"{field} must be project-relative without parent traversal")
    normalized = path.as_posix()
    if normalized in {"", "."}:
        raise ValueError(f"{field} must not be blank")
    return normalized
