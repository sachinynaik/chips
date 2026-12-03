from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

import psycopg
from mcp.server.fastmcp import FastMCP

from chips.compiler.agent_brief import agent_brief_sha256, context_brief_to_agent_projection
from chips.compiler.brief_proof import prove_agent_brief
from chips.compiler.builder import BriefBuilder
from chips.compiler.compressor import OllamaCompressor
from chips.compiler.file_selection import FileSelection
from chips.compiler.models import ContextBrief, EvidenceBundle, EvidenceItem
from chips.compiler.policy import PolicyLoader
from chips.compiler.source_proof import agent_projection_source_proof_issues, source_proof_issues
from chips.harvester.embedding import TextEmbedder
from chips.harvester.repository_scope import RepositoryScope


def _evidence_item_to_wire(e: EvidenceItem) -> dict:
    return {
        "evidence_id": e.evidence_id,
        "kind": e.kind,
        "label": e.label,
        "text": e.text,
        "weight": e.weight,
        "constraint_kind": e.constraint_kind,
        "target": e.target,
        "refs": e.refs,
    }


def evidence_bundle_to_wire(bundle: EvidenceBundle | None) -> dict | None:
    """Serialize an EvidenceBundle for the MCP wire (UUID → str; lists of items).

    Shared by ``BriefModule.get_context_brief`` and ``server.get_context_brief`` so the
    two brief serializers cannot drift on the bundle shape (contract §I.5).
    """
    if bundle is None:
        return None
    return {
        "bundle_id": str(bundle.bundle_id),
        "constraints": [_evidence_item_to_wire(c) for c in bundle.constraints],
        "evidence": [_evidence_item_to_wire(e) for e in bundle.evidence],
    }


def file_selection_to_wire(selection: FileSelection) -> dict:
    """Serialize selected-file provenance without exposing internal UUID objects."""
    return {
        "origin": selection.origin.value,
        "repository_id": str(selection.repository_id) if selection.repository_id else None,
        "candidate_limit": selection.candidate_limit,
        "items": [
            {
                "path": item.path,
                "source_commit_ids": list(item.source_commit_ids),
            }
            for item in selection.items
        ],
        "rejected_candidate_count": selection.rejected_candidate_count,
    }


def agent_brief_to_wire(brief: ContextBrief) -> dict | None:
    """Return the canonical bounded agent payload when lossless evidence exists.

    Legacy decoded briefs can lack an EvidenceBundle. They retain the existing
    MCP fields, but cannot truthfully produce the new citable projection.
    """
    if not isinstance(brief, ContextBrief) or brief.evidence_bundle is None:
        return None
    return context_brief_to_agent_projection(brief)


def verified_agent_brief_to_wire(brief: ContextBrief) -> tuple[dict | None, list[str]]:
    """Never serve agent claims without exact, resolvable source proofs."""
    configured_root = os.environ.get("CHIPS_REPO_ROOT")
    issues = source_proof_issues(
        brief, Path(configured_root) if configured_root else None,
    )
    if issues:
        return None, issues
    projection = agent_brief_to_wire(brief)
    if projection is None:
        return None, ["canonical agent projection is unavailable"]
    if configured_root is not None:
        projection_issues = agent_projection_source_proof_issues(
            projection, Path(configured_root),
        )
        if projection_issues:
            return None, projection_issues
    return projection, []


def served_agent_brief_response(brief: ContextBrief) -> dict:
    """Serve the provable parts of a brief and list what was dropped (D1, contract v0.2).

    ``verified``: every claim proved. ``partial``: unprovable items removed and
    listed in ``dropped``. ``unavailable``: repository-level failure or nothing
    provable; no claims are returned.
    """
    configured_root = os.environ.get("CHIPS_REPO_ROOT")
    proof = prove_agent_brief(brief, Path(configured_root) if configured_root else None)
    if proof.projection is None:
        return {
            "status": "unavailable",
            "brief_id": str(brief.brief_id),
            "issues": proof.issues,
            "dropped": proof.dropped,
        }
    return {
        "status": proof.status,
        "brief_id": str(brief.brief_id),
        "generated_at": brief.generated_at.isoformat(),
        "latency_ms": brief.latency_ms,
        "agent_brief": proof.projection,
        "agent_brief_sha256": agent_brief_sha256(proof.projection),
        "dropped": proof.dropped,
    }


class BriefModule:
    name = "brief"

    def __init__(
        self,
        conn_factory: Callable[[], psycopg.Connection],
        embedder: TextEmbedder,
        compressor: OllamaCompressor,
        policy_loader: PolicyLoader,
        repository_scope: RepositoryScope | None = None,
    ) -> None:
        self._conn_factory = conn_factory
        self._embedder = embedder
        self._compressor = compressor
        self._policy_loader = policy_loader
        self._repository_scope = repository_scope

    def get_context_brief(
        self,
        task: str,
        scope: str | None = None,
        files: list[str] | None = None,
        tenant_id: str | None = None,
    ) -> dict:
        from chips.tenant import require_tenant
        require_tenant(tenant_id)

        conn = self._conn_factory()
        try:
            builder = BriefBuilder(
                conn,
                self._embedder,
                self._compressor,
                policy_loader=self._policy_loader,
                repository_scope=self._repository_scope,
            )
            brief = builder.build_and_log(
                task, scope=scope, files=files, tenant_id=tenant_id,
                include_compressed_context=False,
            )
        finally:
            conn.close()

        return served_agent_brief_response(brief)

    def register(self, app: FastMCP) -> None:
        app.tool()(self.get_context_brief)
