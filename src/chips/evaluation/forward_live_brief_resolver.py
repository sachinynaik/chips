"""Bind a live MCP brief to frozen task source and an exact compiler build."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from uuid import UUID

from chips.compiler.agent_brief import agent_brief_sha256, context_brief_to_agent_projection
from chips.compiler.brief_snapshot_repository import BriefSnapshotRepository, BriefSnapshotUnavailableError
from chips.compiler.source_proof import source_proof_issues
from chips.evaluation.forward import ForwardTask, PersistedBrief
from chips.evaluation.forward_execution import PersistedBriefResolver


def compiler_build_manifest(repo_root: Path) -> tuple[str, dict[str, str]]:
    """Hash every Python source file, dependency identity and the served policy, including dirty files."""
    root = repo_root.resolve()
    paths = sorted(
        (
            path for path in (root / "src" / "chips").rglob("*.py")
            if path.is_file()
        ),
        key=lambda path: path.relative_to(root).as_posix(),
    )
    paths.extend(path for path in (root / "pyproject.toml", root / "uv.lock") if path.is_file())
    if not paths:
        raise ValueError("compiler source manifest is empty")
    entries = {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in paths
    }
    # E3: the policy the MCP server loads (chips.mcp.bus._get_policy_loader)
    # shapes every brief, so its path and bytes are part of the build. A missing
    # policy is recorded as "absent" rather than silently omitted.
    configured = os.environ.get("CHIPS_POLICY_FILE")
    if configured:
        policy = Path(configured)
        policy = (policy if policy.is_absolute() else root / policy).resolve()
        policy_key = f"policy:{policy.as_posix()}"
    else:
        policy = root / "cortex_policy.yaml"
        policy_key = "policy:cortex_policy.yaml"
    entries[policy_key] = (
        hashlib.sha256(policy.read_bytes()).hexdigest() if policy.is_file() else "absent"
    )
    digest = hashlib.sha256()
    for name, file_hash in sorted(entries.items()):
        digest.update(f"{name}\0{file_hash}\n".encode("utf-8"))
    return f"sha256:{digest.hexdigest()}", entries


def make_live_mcp_persisted_brief_resolver(
    repository: BriefSnapshotRepository,
    *,
    tenant_id: str | None,
    source_root: Path,
    compiler_root: Path,
    expected_agent_brief_sha256: str,
    expected_compiler_build_identity: str,
) -> PersistedBriefResolver:
    """Resolve only the audited projection from an unchanged local compiler build."""

    def resolve(task: ForwardTask, brief_artifact_id: str) -> PersistedBrief | None:
        prefix, separator, raw_id = brief_artifact_id.partition(":")
        if prefix != "brief" or separator != ":":
            return None
        try:
            brief_id = UUID(raw_id)
        except ValueError:
            return None
        if str(brief_id) != raw_id:
            return None
        actual_build_identity, _ = compiler_build_manifest(compiler_root)
        if actual_build_identity != expected_compiler_build_identity:
            return None
        try:
            brief = repository.get_for_tenant(brief_id, tenant_id)
        except BriefSnapshotUnavailableError:
            return None
        if brief.task != task.task_text or source_proof_issues(brief, source_root):
            return None
        # E1: the brief's own file selection is scored as compiled; it is not
        # required to equal the task's paths.
        if any(item.source_commit_ids != (task.base_revision,) for item in brief.file_selection.items):
            return None
        projection = context_brief_to_agent_projection(brief)
        if agent_brief_sha256(projection) != expected_agent_brief_sha256:
            return None
        return PersistedBrief(
            task=task,
            brief=brief,
            base_revision=task.base_revision,
            brief_artifact_id=brief_artifact_id,
            compiler_build_identity=actual_build_identity,
        )

    return resolve
