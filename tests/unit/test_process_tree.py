"""run_killing_tree: subprocess.run semantics, but a timeout or abort kills the whole tree (L18)."""

from __future__ import annotations

import inspect
import logging
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest

from chips.evaluation import (
    forward_baseline_compiler,
    forward_baseline_harvester,
    forward_mutations,
    forward_verifier,
)
from chips.process_tree import kill_process_tree, run_killing_tree
from chips.verifier.pyrefly_execution import execute_pyrefly_check
# Aliased: a module-level name starting with "Test" is collected by pytest and warns.
from chips.verifier.test_execution import TestCommand as VerifierTestCommand
from chips.verifier.test_execution import execute_test_command


def _grandchild_script(work: Path, *, live_seconds: int) -> tuple[str, Path, Path]:
    """A child that starts a grandchild, waits until it runs, then idles."""
    spawned = work / "grandchild-spawned"
    survived = work / "grandchild-survived"
    grandchild = (
        "import pathlib, time; "
        f"pathlib.Path({str(spawned)!r}).write_text('up'); time.sleep({live_seconds}); "
        f"pathlib.Path({str(survived)!r}).write_text('alive')"
    )
    child = "\n".join(
        [
            "import pathlib, subprocess, sys, time",
            f"subprocess.Popen([sys.executable, '-c', {grandchild!r}])",
            "deadline = time.monotonic() + 10",
            f"while not pathlib.Path({str(spawned)!r}).exists() and time.monotonic() < deadline:",
            "    time.sleep(0.05)",
            "time.sleep(30)",
        ]
    )
    return child, spawned, survived


def _fresh(tmp_path: Path) -> Path:
    # conftest's tmp_path is a fixed, uncleaned path: a marker from a bad run
    # would fail every later run (ci-engineer N1).
    work = tmp_path / uuid4().hex
    work.mkdir(parents=True)
    return work


def test_returns_what_subprocess_run_returns() -> None:
    script = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"

    completed = run_killing_tree(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=30
    )

    assert isinstance(completed, subprocess.CompletedProcess)
    assert completed.returncode == 3
    assert completed.stdout.strip() == "out"
    assert completed.stderr.strip() == "err"


def test_passes_input_cwd_and_env(tmp_path: Path) -> None:
    work = _fresh(tmp_path)
    script = "import os, sys; print(sys.stdin.read(), os.getcwd(), os.environ['PT_PROBE'])"

    completed = run_killing_tree(
        [sys.executable, "-c", script],
        input="hello",
        cwd=work,
        env={**os.environ, "PT_PROBE": "probe"},
        capture_output=True,
        text=True,
        timeout=30,
    )

    stdin_text, cwd_text, probe = completed.stdout.split()
    assert (stdin_text, Path(cwd_text).resolve(), probe) == ("hello", work.resolve(), "probe")


def test_check_raises_called_process_error() -> None:
    with pytest.raises(subprocess.CalledProcessError) as raised:
        run_killing_tree(
            [sys.executable, "-c", "import sys; sys.exit(2)"],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
    assert raised.value.returncode == 2


def test_timeout_raises_timeout_expired_with_partial_output() -> None:
    script = "import sys, time; print('partial', flush=True); time.sleep(30)"

    with pytest.raises(subprocess.TimeoutExpired) as raised:
        run_killing_tree([sys.executable, "-c", script], capture_output=True, text=True, timeout=2)

    output = raised.value.output
    text = output.decode() if isinstance(output, bytes) else output
    assert "partial" in (text or "")


@pytest.fixture
def kill_log(monkeypatch, caplog):
    """The kill's own log, so a surviving grandchild says whether the kill failed (N2)."""
    # migrations/env.py's fileConfig() disables loggers that already exist.
    monkeypatch.setattr(logging.getLogger("chips.process_tree"), "disabled", False)
    caplog.set_level(logging.WARNING, logger="chips.process_tree")
    return lambda: caplog.text or "no kill failure was logged (suspect a grandchild the kill did not see)"


# Timing (root-claude F3, PR #17): the grandchild must be running well before the
# kill, its marker must fall well after the kill, and the check well after that,
# so machine load (an act gate, a DB run) cannot fail these tests on timing alone.
_TIMEOUT_SECONDS = 8
_GRANDCHILD_LIVE_SECONDS = 12
_SETTLE_SECONDS = 14


def test_timeout_leaves_no_grandchild_running(tmp_path: Path, kill_log) -> None:
    # subprocess.run kills only the direct child: the grandchild kept running and
    # held the output pipes, so the call blocked well past its timeout.
    child, spawned, survived = _grandchild_script(
        _fresh(tmp_path), live_seconds=_GRANDCHILD_LIVE_SECONDS
    )

    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_killing_tree(
            [sys.executable, "-c", child], capture_output=True, text=True, timeout=_TIMEOUT_SECONDS
        )
    elapsed = time.monotonic() - started
    time.sleep(_SETTLE_SECONDS)

    assert spawned.exists(), "the grandchild never started, so nothing was tested"
    assert elapsed < _TIMEOUT_SECONDS + 6, "the final read waited on pipes a surviving grandchild held"
    assert not survived.exists(), f"the grandchild outlived the timeout kill: {kill_log()}"


def test_an_abort_leaves_no_grandchild_running(tmp_path: Path, monkeypatch, kill_log) -> None:
    child, spawned, survived = _grandchild_script(
        _fresh(tmp_path), live_seconds=_GRANDCHILD_LIVE_SECONDS
    )
    real_communicate = subprocess.Popen.communicate

    def abort_once_the_grandchild_runs(self, input=None, timeout=None):
        # Only the command under test aborts; taskkill's own run() works normally.
        if child not in self.args:
            return real_communicate(self, input, timeout)
        deadline = time.monotonic() + 10
        while not spawned.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        raise KeyboardInterrupt

    monkeypatch.setattr(subprocess.Popen, "communicate", abort_once_the_grandchild_runs)
    with pytest.raises(KeyboardInterrupt):
        run_killing_tree([sys.executable, "-c", child], capture_output=True, text=True, timeout=60)
    monkeypatch.undo()
    time.sleep(_SETTLE_SECONDS)

    assert spawned.exists(), "the grandchild never started, so nothing was tested"
    assert not survived.exists(), f"the grandchild outlived the abort: {kill_log()}"


def test_verifier_test_command_timeout_leaves_no_grandchild_running(
    tmp_path: Path, kill_log
) -> None:
    # L18: execute_test_command defaulted to subprocess.run.
    child, spawned, survived = _grandchild_script(
        _fresh(tmp_path), live_seconds=_GRANDCHILD_LIVE_SECONDS
    )

    observation = execute_test_command(
        VerifierTestCommand(
            check_id="t",
            command=(sys.executable, "-c", child),
            timeout_seconds=_TIMEOUT_SECONDS,
        )
    )
    time.sleep(_SETTLE_SECONDS)

    assert spawned.exists(), "the grandchild never started, so nothing was tested"
    assert observation.payload["timed_out"] is True
    assert not survived.exists(), f"the grandchild outlived the verifier timeout: {kill_log()}"


@pytest.mark.parametrize(
    ("function", "parameter"),
    [
        (execute_pyrefly_check, "runner"),
        (forward_verifier.execute_forward_verification, "run_process"),
        (forward_verifier.execute_forward_baseline_preflight, "run_process"),
        (forward_baseline_compiler.compile_forward_brief_in_baseline, "run_process"),
        (forward_baseline_harvester.provision_forward_evidence_in_baseline, "run_process"),
        (forward_mutations.run_targeted_mutations, "run_process"),
    ],
    ids=[
        "pyrefly_check",
        "forward_verification",
        "forward_baseline",
        "baseline_compiler",
        "baseline_harvester",
        "targeted_mutations",
    ],
)
def test_long_running_entry_points_default_to_the_tree_killing_runner(function, parameter) -> None:
    assert inspect.signature(function).parameters[parameter].default is run_killing_tree

class _AbortingPopen:
    """communicate() raises the scripted abort; records the kill and the reap."""

    abort: BaseException = KeyboardInterrupt()
    last: "_AbortingPopen | None" = None

    def __init__(self, args, **kwargs):
        self.args = args
        self.pid = 4321
        self.returncode = None
        self.waited = False
        _AbortingPopen.last = self

    def communicate(self, input=None, timeout=None):
        raise _AbortingPopen.abort

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        self.waited = True
        return self.returncode


def test_a_failing_tree_kill_does_not_replace_the_abort(monkeypatch) -> None:
    # R7: a taskkill timeout inside the kill replaced the KeyboardInterrupt.
    _AbortingPopen.abort = KeyboardInterrupt()
    monkeypatch.setattr("chips.process_tree.subprocess.Popen", _AbortingPopen)

    def kill_times_out(process):
        raise subprocess.TimeoutExpired(["taskkill.exe"], 10)

    monkeypatch.setattr("chips.process_tree.kill_process_tree", kill_times_out)

    with pytest.raises(KeyboardInterrupt):
        run_killing_tree(["tool"], capture_output=True, text=True, timeout=5)


def test_an_abort_reaps_the_killed_child(monkeypatch) -> None:
    # R7: nothing waited for the killed child, leaving a zombie until GC.
    _AbortingPopen.abort = RuntimeError("boom")
    monkeypatch.setattr("chips.process_tree.subprocess.Popen", _AbortingPopen)
    monkeypatch.setattr("chips.process_tree.kill_process_tree", lambda process: process.kill())

    with pytest.raises(RuntimeError, match="boom"):
        run_killing_tree(["tool"], capture_output=True, text=True, timeout=5)

    assert _AbortingPopen.last is not None and _AbortingPopen.last.waited is True


class _TimingOutPopen(_AbortingPopen):
    """communicate() always times out, as when the pipes stay held."""

    def communicate(self, input=None, timeout=None):
        raise subprocess.TimeoutExpired(self.args, timeout or 0)


@pytest.mark.parametrize(
    "kill_error",
    [subprocess.TimeoutExpired(["taskkill.exe"], 10), OSError("taskkill missing")],
    ids=["taskkill_timeout", "os_error"],
)
def test_a_failing_tree_kill_does_not_replace_the_timeout(monkeypatch, caplog, kill_error) -> None:
    # root-claude F2: a kill that failed on the timeout path escaped in place of the
    # command's TimeoutExpired (or as taskkill's own, naming the wrong command).
    monkeypatch.setattr("chips.process_tree.subprocess.Popen", _TimingOutPopen)

    def kill_fails(process):
        raise kill_error

    monkeypatch.setattr("chips.process_tree.kill_process_tree", kill_fails)
    monkeypatch.setattr(logging.getLogger("chips.process_tree"), "disabled", False)

    with caplog.at_level(logging.WARNING, logger="chips.process_tree"):
        with pytest.raises(subprocess.TimeoutExpired) as raised:
            run_killing_tree(["tool"], capture_output=True, text=True, timeout=5)

    assert raised.value.cmd == ["tool"]
    assert _TimingOutPopen.last is not None and _TimingOutPopen.last.returncode == -9
    assert any("tree kill failed" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize(("returncode", "logged"), [(0, False), (128, True)])
def test_a_failing_taskkill_exit_code_is_logged(monkeypatch, caplog, returncode, logged) -> None:
    # root-claude N4: taskkill ran with check=False and its exit code was dropped, so
    # a kill that failed this way left no trace.
    process = _AbortingPopen(["tool"])
    monkeypatch.setattr("chips.process_tree.sys.platform", "win32")
    monkeypatch.setattr(
        "chips.process_tree.subprocess.run",
        lambda args, **kwargs: SimpleNamespace(returncode=returncode, stderr=b"ERROR: access denied"),
    )
    monkeypatch.setattr(logging.getLogger("chips.process_tree"), "disabled", False)

    with caplog.at_level(logging.WARNING, logger="chips.process_tree"):
        kill_process_tree(process)

    messages = [record.getMessage() for record in caplog.records]
    assert any("128" in m and "access denied" in m and "4321" in m for m in messages) is logged
    assert process.returncode == -9, "the direct child is still killed"


def test_a_failing_tree_kill_during_an_abort_is_logged(monkeypatch, caplog) -> None:
    _AbortingPopen.abort = KeyboardInterrupt()
    monkeypatch.setattr("chips.process_tree.subprocess.Popen", _AbortingPopen)

    def kill_fails(process):
        raise OSError("taskkill missing")

    monkeypatch.setattr("chips.process_tree.kill_process_tree", kill_fails)
    monkeypatch.setattr(logging.getLogger("chips.process_tree"), "disabled", False)

    with caplog.at_level(logging.WARNING, logger="chips.process_tree"):
        with pytest.raises(KeyboardInterrupt):
            run_killing_tree(["tool"], capture_output=True, text=True, timeout=5)

    assert any("tree kill failed" in r.getMessage() for r in caplog.records)
