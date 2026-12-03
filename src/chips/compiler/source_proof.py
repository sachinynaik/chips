"""Fail-closed proof of source-backed claims in an agent-facing brief.

The supported v1 proof is an exact Git span. A semantic summary is not proven
merely because it links to a file: the claim text must equal the source quote.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

from chips.compiler.file_selection import FileSelectionOrigin, is_admissible_repository_path
from chips.compiler.models import ContextBrief, EvidenceItem

_REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def current_clean_revision(repo_root: Path, paths: list[str]) -> str | None:
    """Bind explicit paths to HEAD only when every path is tracked and unchanged."""
    if not paths or any(not is_admissible_repository_path(path) for path in paths):
        return None
    try:
        top = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--show-toplevel"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5,
        )
        head = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--verify", "HEAD"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5,
        )
        status = subprocess.run(
            ["git", "-C", str(repo_root), "status", "--porcelain", "--untracked-files=all", "--", *paths],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if (
        top.returncode != 0 or head.returncode != 0 or status.returncode != 0
        or Path(top.stdout.strip()).resolve() != repo_root.resolve()
        or status.stdout.strip() or not _REVISION.fullmatch(head.stdout.strip())
    ):
        return None
    revision = head.stdout.strip()
    if any(_git_blob(repo_root, revision, path) is None for path in paths):
        return None
    return revision


def source_lines(text: str) -> list[str]:
    """Split on newline only, as tree-sitter numbers lines (A4).

    ``str.splitlines`` also breaks on form feed, U+2028 and other separators,
    which shifts every later line number against the parser's spans.
    """
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    # A CRLF ending is a line ending, not content: blobs committed with CRLF
    # must still prove LF quotes (numbering is unaffected).
    return [line[:-1] if line.endswith("\r") else line for line in lines]


_BLOB_CACHE: dict[tuple[str, str, str], str] = {}
_BLOB_CACHE_LIMIT = 512


def _git_blob(repo_root: Path, revision: str, path: str) -> str | None:
    """Return the UTF-8 blob at a full revision; successes are memoized (A3).

    A blob addressed by a full commit SHA and path is immutable, so a cached
    success can never go stale. Failures are not cached: the revision may be
    fetched later.
    """
    if not _REVISION.fullmatch(revision) or not is_admissible_repository_path(path):
        return None
    key = (str(repo_root.resolve()), revision, path)
    cached = _BLOB_CACHE.get(key)
    if cached is not None:
        return cached
    blob = _read_git_blob(repo_root, revision, path)
    if blob is not None:
        if len(_BLOB_CACHE) >= _BLOB_CACHE_LIMIT:
            _BLOB_CACHE.pop(next(iter(_BLOB_CACHE)))
        _BLOB_CACHE[key] = blob
    return blob


def _read_git_blob(repo_root: Path, revision: str, path: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_root), "show", f"{revision}:{path}"],
            stdin=subprocess.DEVNULL, capture_output=True, check=False, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    try:
        return result.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _proves_exact_span(item: EvidenceItem, repo_root: Path) -> bool:
    refs = item.refs.get("evidence_refs")
    if not isinstance(refs, list) or not refs:
        return False
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        revision = ref.get("revision")
        path = ref.get("path")
        start = ref.get("start_line")
        end = ref.get("end_line")
        quote = ref.get("quote")
        if not isinstance(revision, str) or not isinstance(path, str):
            continue
        if type(start) is not int or type(end) is not int or start < 1 or end < start:
            continue
        if not isinstance(quote, str) or not quote or item.text != quote:
            continue
        blob = _git_blob(repo_root, revision, path)
        if blob is None:
            continue
        lines = source_lines(blob)
        if end <= len(lines) and "\n".join(lines[start - 1:end]) == quote:
            return True
    return False


def agent_projection_source_proof_issues(projection: dict, repo_root: Path) -> list[str]:
    """Recheck every compact wire excerpt against its exact frozen Git span."""
    issues: list[str] = []
    for bucket in ("constraint_evidence", "evidence"):
        for item in projection.get(bucket, []):
            evidence_id = item.get("evidence_id", "unknown")
            text = item.get("text")
            refs = item.get("refs", {}).get("evidence_refs")
            if not isinstance(text, str) or not text or not isinstance(refs, list) or not refs:
                issues.append(f"{evidence_id}: compact source proof is absent")
                continue
            if not any(
                isinstance(ref, dict)
                and ref.get("kind") == "git_span"
                and isinstance(ref.get("revision"), str)
                and isinstance(ref.get("path"), str)
                and type(ref.get("start_line")) is int
                and type(ref.get("end_line")) is int
                and ref["start_line"] >= 1
                and ref["end_line"] >= ref["start_line"]
                and ref.get("quote_sha256") == hashlib.sha256(text.encode("utf-8")).hexdigest()
                and (
                    (blob := _git_blob(repo_root, ref["revision"], ref["path"])) is not None
                    and ref["end_line"] <= len(source_lines(blob))
                    and "\n".join(source_lines(blob)[ref["start_line"] - 1:ref["end_line"]]) == text
                )
                for ref in refs
            ):
                issues.append(f"{evidence_id}: compact Git span does not prove text")
    return issues


def source_proof_issues(brief: ContextBrief, repo_root: Path | None) -> list[str]:
    """List reasons the entire agent projection cannot be proved from Git."""
    issues: list[str] = []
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
        issues.append("evidence bundle belongs to a different brief")
    if (
        not brief.file_selection.items
        and not brief.evidence_bundle.evidence
        and not brief.evidence_bundle.constraints
    ):
        issues.append("brief contains no source-backed evidence")

    selected = {item.path for item in brief.file_selection.items}
    if selected and current_clean_revision(repo_root, sorted(selected)) is None:
        issues.append("selected files are not all clean files at the current revision")
    for item in brief.file_selection.items:
        if not item.source_commit_ids:
            issues.append(f"selected file has no revision: {item.path}")
        elif not any(_git_blob(repo_root, rev, item.path) is not None for rev in item.source_commit_ids):
            issues.append(f"selected file cannot be resolved at its revision: {item.path}")
    for path in brief.retrieved.files:
        if path not in selected:
            issues.append(f"retrieved file is not revision-bound: {path}")
    evidence_by_id = {
        item.evidence_id: item for item in brief.evidence_bundle.evidence
    }
    for symbol in brief.retrieved.symbols:
        item = evidence_by_id.get(symbol)
        if item is None or not _proves_exact_span(item, repo_root):
            issues.append(f"retrieved symbol lacks source-span proof: {symbol}")
    for test_path in brief.retrieved.tests:
        if brief.file_selection.origin != FileSelectionOrigin.EXPLICIT or test_path not in selected:
            issues.append(f"related test is not an explicitly revision-bound path: {test_path}")

    for item in brief.evidence_bundle.evidence:
        if not _proves_exact_span(item, repo_root):
            issues.append(f"evidence has no exact source-span proof: {item.evidence_id}")
    for item in brief.evidence_bundle.constraints:
        if not _proves_exact_span(item, repo_root):
            issues.append(f"constraint has no exact source-span proof: {item.evidence_id}")
    proved_constraints = {
        text
        for item in brief.evidence_bundle.constraints
        for text in (item.text, item.refs.get("rendered_text"))
        if isinstance(text, str)
    }
    for index, claim in enumerate(brief.hard_constraints + brief.forbidden_edits + brief.allowed_edits):
        if claim not in proved_constraints:
            issues.append(f"policy claim {index} has no source-span proof")
    return issues
