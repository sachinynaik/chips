"""Per-item source proof for the served agent brief (owner ruling D1, 2026-11-30).

The strict whole-brief check (``source_proof.source_proof_issues``) stays for
evaluation, where an arm must be fully proved. Serving is per item: every
claim that cannot be proved from Git is removed from the projection and listed
in ``dropped`` with a reason from a fixed enum; the rest is served. Only
repository-level failures, or nothing provable at all, make the brief
``unavailable``.
"""
from __future__ import annotations

import hashlib
import subprocess
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from chips.compiler.agent_brief import context_brief_to_agent_projection
from chips.compiler.file_selection import FileSelectionOrigin
from chips.compiler.models import ContextBrief
from chips.compiler.source_proof import (
    _git_blob,
    _proves_exact_span,
    current_clean_revision,
    source_lines,
)

DropReason = Literal[
    "no_exact_source_span", "file_not_clean", "over_budget", "injection_cap",
    "unverified_constraint", "stale_pointer",
]


@dataclass(frozen=True)
class AgentBriefProof:
    status: Literal["verified", "partial", "unavailable"]
    projection: dict[str, Any] | None
    dropped: list[dict[str, str]] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def _repository_issues(brief: ContextBrief, repo_root: Path | None) -> list[str]:
    if repo_root is None or not repo_root.is_dir():
        return ["source repository root is not configured"]
    try:
        top = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--show-toplevel"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ["source repository cannot be inspected"]
    if top.returncode != 0 or Path(top.stdout.strip()).resolve() != repo_root.resolve():
        return ["source repository root is not a Git repository root"]
    if brief.evidence_bundle is None:
        return ["evidence bundle is absent"]
    if brief.evidence_bundle.bundle_id != brief.brief_id:
        return ["evidence bundle belongs to a different brief"]
    return []


def _compact_item_proved(item: dict[str, Any], repo_root: Path) -> bool:
    text = item.get("text")
    refs = item.get("refs", {}).get("evidence_refs")
    if not isinstance(text, str) or not text or not isinstance(refs, list):
        return False
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    for ref in refs:
        if not (
            isinstance(ref, dict) and ref.get("kind") == "git_span"
            and isinstance(ref.get("revision"), str) and isinstance(ref.get("path"), str)
            and type(ref.get("start_line")) is int and type(ref.get("end_line")) is int
            and 1 <= ref["start_line"] <= ref["end_line"] and ref.get("quote_sha256") == digest
        ):
            continue
        blob = _git_blob(repo_root, ref["revision"], ref["path"])
        if blob is None:
            continue
        lines = source_lines(blob)
        if ref["end_line"] <= len(lines) and "\n".join(lines[ref["start_line"] - 1:ref["end_line"]]) == text:
            return True
    return False


def prove_agent_brief(brief: ContextBrief, repo_root: Path | None) -> AgentBriefProof:
    fatal = _repository_issues(brief, repo_root)
    if fatal:
        return AgentBriefProof("unavailable", None, [], fatal)
    assert repo_root is not None and brief.evidence_bundle is not None
    dropped: list[dict[str, str]] = []
    seen: set[str] = set()

    def drop(item_id: str, reason: DropReason) -> None:
        if item_id not in seen:
            seen.add(item_id)
            dropped.append({"id": item_id, "reason": reason})

    kept_files = []
    for item in brief.file_selection.items:
        clean = current_clean_revision(repo_root, [item.path])
        if clean is not None and item.source_commit_ids and any(
            _git_blob(repo_root, revision, item.path) is not None for revision in item.source_commit_ids
        ):
            kept_files.append(item)
        else:
            drop(f"file:{item.path}", "file_not_clean")
    kept_paths = {item.path for item in kept_files}
    files = []
    for path in brief.retrieved.files:
        if path in kept_paths:
            files.append(path)
        else:
            drop(f"file:{path}", "file_not_clean")

    evidence = []
    for item in brief.evidence_bundle.evidence:
        if _proves_exact_span(item, repo_root):
            evidence.append(item)
        else:
            drop(item.evidence_id, "no_exact_source_span")
    proved_ids = {item.evidence_id for item in evidence}
    symbols = []
    for symbol in brief.retrieved.symbols:
        if symbol in proved_ids:
            symbols.append(symbol)
        else:
            drop(symbol, "no_exact_source_span")
    tests = []
    for test_path in brief.retrieved.tests:
        if brief.file_selection.origin == FileSelectionOrigin.EXPLICIT and test_path in kept_paths:
            tests.append(test_path)
        else:
            drop(f"test:{test_path}", "no_exact_source_span")

    constraints = []
    for item in brief.evidence_bundle.constraints:
        if _proves_exact_span(item, repo_root):
            constraints.append(item)
        else:
            drop(item.evidence_id, "unverified_constraint")
    proved_texts = {
        text for item in constraints
        for text in (item.text, item.refs.get("rendered_text")) if isinstance(text, str)
    }
    policy: dict[str, list[str]] = {"hard": [], "forbidden": [], "allowed": []}
    index = 0
    for bucket, claims in (("hard", brief.hard_constraints), ("forbidden", brief.forbidden_edits),
                           ("allowed", brief.allowed_edits)):
        for claim in claims:
            if claim in proved_texts:
                policy[bucket].append(claim)
            else:
                drop(f"policy:{index}", "unverified_constraint")
            index += 1

    if not kept_files and not evidence and not constraints:
        return AgentBriefProof("unavailable", None, dropped, ["brief contains no source-backed evidence"])

    pruned = replace(
        brief,
        file_selection=replace(brief.file_selection, items=tuple(kept_files)),
        retrieved=replace(brief.retrieved, files=files, symbols=symbols, tests=tests),
        hard_constraints=policy["hard"], forbidden_edits=policy["forbidden"],
        allowed_edits=policy["allowed"],
        evidence_bundle=replace(brief.evidence_bundle, evidence=evidence, constraints=constraints),
    )
    projection = context_brief_to_agent_projection(pruned)
    assert projection is not None
    for bucket in ("evidence", "constraint_evidence"):
        kept = []
        for item in projection.get(bucket, []):
            if _compact_item_proved(item, repo_root):
                kept.append(item)
            else:
                drop(item.get("evidence_id", "unknown"), "no_exact_source_span")
        projection[bucket] = kept
    # S2-2: re-check emptiness after compact pruning; never serve an empty "partial".
    if not kept_files and not projection.get("evidence") and not projection.get("constraint_evidence"):
        return AgentBriefProof("unavailable", None, dropped, ["brief contains no source-backed evidence"])
    return AgentBriefProof("partial" if dropped else "verified", projection, dropped, [])
