"""Harvest forward-pilot evidence with the frozen baseline checkout's daemon."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

from chips.evaluation.environment import (
    ReplayDatabaseTarget,
    ensure_replay_database,
    replay_database_target,
)
from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_baseline_environment import baseline_child_environment
from chips.evaluation.runtime import ForwardTaskEvidence, ReplayRuntimeConfig
from chips.process_tree import run_killing_tree


BaselineProcessRunner = Callable[..., subprocess.CompletedProcess[str]]
TargetFactory = Callable[[str, str], ReplayDatabaseTarget]
TargetProvisioner = Callable[[ReplayDatabaseTarget], None]
FreshnessChecker = Callable[[str], None]
MigrationRunner = Callable[[str], None]
WorktreeRevisionResolver = Callable[[Path], str]

_BASELINE_HARVESTER_PROGRAM = """
import inspect
import json
import sys

from chips.ops.harvest import build_daemon

request = json.load(sys.stdin)
daemon_kwargs = dict(request)
database_url = daemon_kwargs.pop("database_url")
repo_path = daemon_kwargs.pop("repo_path")
backfill_limit = daemon_kwargs.pop("backfill_limit")
scope = daemon_kwargs.pop("repository_scope", None)
scoped = False
# E1: harvest under the compiler's scope. A baseline that predates repository
# scoping has no scoped storage and ignores CHIPS_REPOSITORY_ID when it
# compiles, so it stays unscoped on both sides and says so.
if scope is not None and "repository_id" in inspect.signature(build_daemon).parameters:
    daemon_kwargs["repository_id"] = scope["repository_id"]
    daemon_kwargs["tenant_id"] = scope["tenant_id"]
    scoped = True
daemon = build_daemon(database_url=database_url, repo_path=repo_path, **daemon_kwargs)
count = daemon.run_once(limit=backfill_limit)
sys.stdout.write(json.dumps({"harvested_count": count, "repository_scoped": scoped}, sort_keys=True))
"""


def _target_factory(database_url: str, task_id: str) -> ReplayDatabaseTarget:
    return replay_database_target(database_url, task_id=task_id)


def _resolve_worktree_revision(worktree: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(worktree), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    revision = result.stdout.strip()
    if not revision:
        raise ValueError("baseline harvester revision resolver returned an empty revision")
    return revision


def provision_forward_evidence_in_baseline(
    task: ForwardTask,
    *,
    worktree: Path,
    config: ReplayRuntimeConfig,
    environment: Mapping[str, str],
    daemon_kwargs: Mapping[str, Any],
    assert_fresh: FreshnessChecker,
    migrate: MigrationRunner,
    target_factory: TargetFactory = _target_factory,
    ensure_target: TargetProvisioner = ensure_replay_database,
    run_process: BaselineProcessRunner = run_killing_tree,
    resolve_worktree_revision: WorktreeRevisionResolver = _resolve_worktree_revision,
    python_executable: str = sys.executable,
    repository_id: str | None = None,
    tenant_id: str | None = None,
) -> ForwardTaskEvidence:
    """Provision a fresh target and derive facts with baseline daemon code only."""
    if resolve_worktree_revision(worktree) != task.base_revision:
        raise ValueError("baseline harvester checked-out revision does not match the forward task")
    if {
        "database_url", "repo_path", "backfill_limit", "repository_scope", "repository_id", "tenant_id",
    }.intersection(daemon_kwargs):
        raise ValueError("baseline harvester daemon_kwargs must not override source identity")

    target = target_factory(config.database_url, task.task_id)
    ensure_target(target)
    assert_fresh(target.url)
    migrate(target.url)
    request = {
        "database_url": target.url,
        "repo_path": str(worktree),
        "backfill_limit": config.backfill_limit,
        **dict(daemon_kwargs),
    }
    if repository_id is not None:
        request["repository_scope"] = {"repository_id": repository_id, "tenant_id": tenant_id}
    try:
        result = run_process(
            [python_executable, "-c", _BASELINE_HARVESTER_PROGRAM],
            cwd=worktree,
            input=json.dumps(request, sort_keys=True),
            # E8: a full backfill embeds many commits; bound it, never unbounded.
            timeout=2 * 60 * 60,
            text=True,
            capture_output=True,
            check=True,
            env=baseline_child_environment(worktree, environment, database_url=target.url),
        )
    except subprocess.CalledProcessError as error:
        stderr = error.stderr.strip() if isinstance(error.stderr, str) else ""
        detail = stderr or "no stderr captured"
        raise RuntimeError(
            f"baseline harvester subprocess failed (exit {error.returncode}): {detail}"
        ) from error
    harvested_count = _harvested_count_from_output(result.stdout)
    return ForwardTaskEvidence(
        task_id=task.task_id,
        base_revision=task.base_revision,
        target=target,
        worktree=worktree,
        harvested_count=harvested_count,
    )


def _harvested_count_from_output(stdout: str) -> int:
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as error:
        raise ValueError("baseline harvester output is not valid JSON") from error
    count = payload.get("harvested_count") if isinstance(payload, dict) else None
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError("baseline harvester output must contain a non-negative harvested_count")
    return count
