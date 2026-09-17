"""Compile a forward-treatment brief with the frozen baseline checkout's code."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import json
from pathlib import Path
import subprocess
import sys
from typing import Any
from uuid import UUID

from chips.compiler.brief_snapshot_repository import BriefSnapshotRepository
from chips.evaluation.forward import ForwardTask, PersistedBrief
from chips.evaluation.forward_baseline_environment import baseline_child_environment
from chips.harvester.repository_scope import RepositoryScope


BaselineProcessRunner = Callable[..., subprocess.CompletedProcess[str]]
ConnectionFactory = Callable[[], Any]
SnapshotRepositoryFactory = Callable[[Any], BriefSnapshotRepository]
WorktreeRevisionResolver = Callable[[Path], str]

_BASELINE_COMPILER_PROGRAM = """
import json
import sys

from chips.mcp.server import get_context_brief

request = json.load(sys.stdin)
brief = get_context_brief(
    request["task"],
    scope=request["scope"],
    files=request["files"],
    tenant_id=request["tenant_id"],
)
sys.stdout.write(json.dumps({"brief_id": brief["brief_id"]}, sort_keys=True))
"""


def _resolve_worktree_revision(worktree: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(worktree), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    revision = result.stdout.strip()
    if not revision:
        raise ValueError("baseline compiler revision resolver returned an empty revision")
    return revision


def _snapshot_repository(connection: Any) -> BriefSnapshotRepository:
    return BriefSnapshotRepository(connection)


def compile_forward_brief_in_baseline(
    task: ForwardTask,
    *,
    worktree: Path,
    tenant_id: str | None,
    repository_id: str,
    database_url: str,
    environment: Mapping[str, str],
    connection_factory: ConnectionFactory,
    repository_factory: SnapshotRepositoryFactory = _snapshot_repository,
    run_process: BaselineProcessRunner = subprocess.run,
    resolve_worktree_revision: WorktreeRevisionResolver = _resolve_worktree_revision,
    python_executable: str = sys.executable,
) -> PersistedBrief:
    """Build through baseline code, then bind its snapshot to observed compiler SHA."""
    if resolve_worktree_revision(worktree) != task.base_revision:
        raise ValueError("baseline compiler checked-out revision does not match the forward task")
    repository_scope = RepositoryScope.from_values(
        repository_id=repository_id,
        tenant_id=tenant_id,
    )

    scoped_environment = dict(environment)
    scoped_environment["CHIPS_REPOSITORY_ID"] = str(repository_scope.repository_id)
    if repository_scope.tenant_id is None:
        scoped_environment.pop("CHIPS_TENANT_ID", None)
    else:
        scoped_environment["CHIPS_TENANT_ID"] = repository_scope.tenant_id

    request = {
        "task": task.task_text,
        "scope": None,
        "files": None,
        "tenant_id": tenant_id,
    }
    result = run_process(
        [python_executable, "-c", _BASELINE_COMPILER_PROGRAM],
        cwd=worktree,
        input=json.dumps(request, sort_keys=True),
        text=True,
        capture_output=True,
        check=True,
        env=baseline_child_environment(worktree, scoped_environment, database_url=database_url),
    )
    brief_id = _brief_id_from_output(result.stdout)

    connection = connection_factory()
    try:
        repository = repository_factory(connection)
        repository.record_forward_compiler_revision(brief_id, tenant_id, task.base_revision)
        snapshot = repository.get_forward_for_tenant(brief_id, tenant_id)
    finally:
        connection.close()

    if snapshot.compiler_revision != task.base_revision:
        raise ValueError("baseline compiler snapshot provenance does not match the forward task")
    return PersistedBrief(
        task=task,
        brief=snapshot.brief,
        base_revision=task.base_revision,
        brief_artifact_id=f"brief:{brief_id}",
        compiler_revision=snapshot.compiler_revision,
    )


def _brief_id_from_output(stdout: str) -> UUID:
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as error:
        raise ValueError("baseline compiler output is not valid JSON") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("brief_id"), str):
        raise ValueError("baseline compiler output must contain a brief_id")
    try:
        brief_id = UUID(payload["brief_id"])
    except ValueError as error:
        raise ValueError("baseline compiler output has an invalid brief_id") from error
    if str(brief_id) != payload["brief_id"]:
        raise ValueError("baseline compiler output has a non-canonical brief_id")
    return brief_id
