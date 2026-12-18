"""Compile a forward-treatment brief with the frozen baseline checkout's code."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
from typing import Any
from uuid import UUID

from chips.compiler.file_selection import explicit_file_selection
from chips.evaluation.evaluator_snapshots import EvaluatorSnapshotRepository
from chips.evaluation.forward import ForwardTask, PersistedBrief
from chips.evaluation.forward_baseline_environment import baseline_child_environment
from chips.harvester.repository_scope import RepositoryScope
from chips.process_tree import run_killing_tree


BaselineProcessRunner = Callable[..., subprocess.CompletedProcess[str]]
ConnectionFactory = Callable[[], Any]
# The baseline path records a derived snapshot (E2), which only the evaluator
# repository can do, so the factory must return one.
SnapshotRepositoryFactory = Callable[[Any], EvaluatorSnapshotRepository]
WorktreeRevisionResolver = Callable[[Path], str]

_BASELINE_COMPILER_PROGRAM = """
from dataclasses import asdict
import json
import sys

import chips.mcp.server as server

captured = None
_original = server.BriefBuilder
class CapturingBuilder(_original):
    def build_and_log(self, *args, **kwargs):
        global captured
        captured = super().build_and_log(*args, **kwargs)
        return captured
server.BriefBuilder = CapturingBuilder

def bundle_payload(bundle):
    if bundle is None:
        return None
    def item_payload(item):
        return {"evidence_id": item.evidence_id, "kind": item.kind, "label": item.label,
                "text": item.text, "weight": item.weight, "constraint_kind": item.constraint_kind,
                "target": item.target, "refs": item.refs}
    return {"schema_version": 1, "bundle_id": str(bundle.bundle_id),
            "constraints": [item_payload(item) for item in bundle.constraints],
            "evidence": [item_payload(item) for item in bundle.evidence]}

request = json.load(sys.stdin)
server.get_context_brief(
    request["task"],
    scope=request["scope"],
    files=request["files"],
    tenant_id=request["tenant_id"],
)
assert captured is not None
snapshot = {
    "schema_version": 1, "brief_schema_version": captured.schema_version,
    "brief_id": str(captured.brief_id), "task": captured.task, "scope": captured.scope,
    "generated_at": captured.generated_at.isoformat(), "latency_ms": captured.latency_ms,
    "task_kind": captured.task_kind, "retrieved": asdict(captured.retrieved),
    "ranked_signals": [asdict(item) for item in captured.ranked_signals],
    "hard_constraints": captured.hard_constraints, "compressed_context": captured.compressed_context,
    "tenant_id": captured.tenant_id,
    "data_sources": {name: {"status": value.status, "detail": value.detail,
        "checked_at": value.checked_at.isoformat() if value.checked_at else None}
        for name, value in captured.data_sources.items()},
    "compression_trace": captured.compression_trace, "forbidden_edits": captured.forbidden_edits,
    "allowed_edits": captured.allowed_edits, "governor_decision": captured.governor_decision,
    "evidence_bundle": bundle_payload(captured.evidence_bundle),
}
sys.stdout.write(json.dumps({"brief_id": str(captured.brief_id), "legacy_snapshot": snapshot}, sort_keys=True))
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


def _snapshot_repository(connection: Any) -> EvaluatorSnapshotRepository:
    return EvaluatorSnapshotRepository(connection)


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
    run_process: BaselineProcessRunner = run_killing_tree,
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
    try:
        result = run_process(
            [python_executable, "-c", _BASELINE_COMPILER_PROGRAM],
            cwd=worktree,
            input=json.dumps(request, sort_keys=True),
            # E8: a hung embedding endpoint must not hang the pilot.
            timeout=15 * 60,
            text=True,
            capture_output=True,
            check=True,
            env=baseline_child_environment(
                worktree,
                scoped_environment,
                database_url=database_url,
                include_user_site=python_executable == sys.executable,
            ),
        )
    except subprocess.CalledProcessError as error:
        stderr = error.stderr.strip() if isinstance(error.stderr, str) else ""
        detail = stderr or "baseline compiler produced no stderr"
        raise RuntimeError(f"baseline compiler failed: {detail}") from error
    brief_id, legacy_snapshot = _brief_result_from_output(result.stdout)

    connection = connection_factory()
    try:
        repository = repository_factory(connection)
        if legacy_snapshot is not None and not repository.has_snapshot_for_tenant(brief_id, tenant_id):
            repository.materialize_legacy_snapshot(brief_id, tenant_id, legacy_snapshot)
        repository.record_forward_compiler_revision(brief_id, tenant_id, task.base_revision)
        snapshot = repository.get_forward_for_tenant(brief_id, tenant_id)
        if task.source_paths:
            brief = replace(
                snapshot.brief,
                file_selection=explicit_file_selection(
                    task.source_paths,
                    repository_id=repository_scope.repository_id,
                    source_commit_ids=(task.base_revision,),
                ),
            )
            # E2: append-only derived row; the compiled brief is never rewritten.
            repository.record_derived_snapshot(brief_id, tenant_id, brief)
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


def _brief_result_from_output(stdout: str) -> tuple[UUID, Mapping[str, Any] | None]:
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
    snapshot = payload.get("legacy_snapshot")
    if snapshot is not None and not isinstance(snapshot, Mapping):
        raise ValueError("baseline compiler legacy_snapshot must be an object")
    return brief_id, snapshot
