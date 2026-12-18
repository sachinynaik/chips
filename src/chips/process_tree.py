"""Run a command like ``subprocess.run``, but end its whole process tree (L18, E6).

``subprocess.run(timeout=...)`` kills only the direct child. A grandchild (an
xdist worker, a server a test started, codex's node process behind a ``.cmd``
shim) keeps running and can hold the output pipes open, so the call blocks
past its timeout and the grandchild keeps acting on the worktree.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import logging
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

logger = logging.getLogger(__name__)

_SIGKILL = 9  # signal.SIGKILL; the signal module lacks it on Windows
_FINAL_READ_SECONDS = 10


def kill_process_tree(process: subprocess.Popen[Any]) -> None:
    """Kill ``process`` and its descendants.

    POSIX relies on ``start_new_session=True`` at spawn, which makes the child's
    pid its process-group id. Call this only while the child is unreaped: once
    reaped, the pid (and group id) may name another process.
    """
    if sys.platform == "win32":
        if process.poll() is None:
            killed = subprocess.run(
                ["taskkill.exe", "/F", "/T", "/PID", str(process.pid)],
                capture_output=True,
                check=False,
                timeout=10,
            )
            if killed.returncode != 0:
                # Not an error for the caller: the child may simply have exited first.
                logger.warning(
                    "taskkill exited %s for pid %s: %s",
                    killed.returncode,
                    process.pid,
                    (killed.stderr or b"").decode(errors="replace").strip(),
                )
    else:
        try:
            # The group outlives its leader, so kill it even if the child exited.
            # Safe while the leader is unreaped: a timed-out communicate() does
            # not reap, so the pid (the group id) cannot have been reused.
            os.killpg(process.pid, _SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    if process.poll() is None:
        process.kill()


def _kill_tree_or_child(process: subprocess.Popen[Any]) -> None:
    """Kill the tree; if that fails, log it and kill at least the direct child."""
    try:
        kill_process_tree(process)
    except Exception:
        logger.warning("Process tree kill failed for pid %s", process.pid, exc_info=True)
        try:
            process.kill()
        except Exception:
            pass


def run_killing_tree(
    args: Sequence[str],
    *,
    input: str | bytes | None = None,
    capture_output: bool = False,
    timeout: float | None = None,
    check: bool = False,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    text: bool = False,
    encoding: str | None = None,
    errors: str | None = None,
) -> subprocess.CompletedProcess[Any]:
    """A shell-free ``subprocess.run`` whose timeout or abort kills the whole tree.

    Raises ``subprocess.TimeoutExpired`` after the tree is killed, with the output
    read so far (on Windows none, if a survivor still holds the pipes: L18), and
    ``CalledProcessError`` under ``check=True``, as ``subprocess.run`` does, so
    callers keep their existing handlers.
    """
    pipe = subprocess.PIPE if capture_output else None
    process = subprocess.Popen(
        list(args),
        stdin=subprocess.PIPE if input is not None else None,
        stdout=pipe,
        stderr=pipe,
        cwd=cwd,
        env=dict(env) if env is not None else None,
        text=text,
        encoding=encoding,
        errors=errors,
        # POSIX: the child leads its own group, so the tree can be killed.
        start_new_session=sys.platform != "win32",
    )
    try:
        stdout, stderr = process.communicate(input, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        # root-claude F2: a kill that fails (taskkill timing out or missing) must
        # not escape in place of the command's own TimeoutExpired.
        _kill_tree_or_child(process)
        try:
            stdout, stderr = process.communicate(timeout=_FINAL_READ_SECONDS)
        except subprocess.TimeoutExpired:
            # Something outside the killed tree still holds the pipes.
            stdout, stderr = error.output, error.stderr
        raise subprocess.TimeoutExpired(
            process.args, timeout or 0, output=stdout, stderr=stderr
        ) from None
    except BaseException:
        # Ctrl-C, a broken stdin pipe, a read error: never leave the tree running.
        # R7: a kill that fails must not replace the abort the caller has to see,
        # and the killed child is reaped.
        if process.returncode is None:
            _kill_tree_or_child(process)
            try:
                process.wait(timeout=5)
            except Exception:
                pass
        raise
    completed = subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
    if check:
        completed.check_returncode()
    return completed
