from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import psycopg

from chips.compiler.classifier import classify_task
from chips.compiler.brief_snapshot import context_brief_to_snapshot
from chips.compiler.compressor import OllamaCompressor
from chips.compiler.learning import BriefLearningService
from chips.compiler.models import ContextBrief, RetrievedItems, SoftContextItem, SourceStatus
from chips.compiler.policy import PolicyLoader
from chips.compiler.constraint_repository import ConstraintRepository
from chips.compiler.decision_log_producer import record_brief_decision
from chips.compiler.evidence import finding_evidence_id
from chips.compiler.evidence_bundle import assemble_evidence_bundle
from chips.compiler.evidence_bundle_persistence import evidence_bundle_to_payload
from chips.compiler.file_selection import (
    FileSelection,
    FileSelectionOrigin,
    explicit_file_selection,
)
from chips.compiler.constraints import (
    assemble_forbidden_edits,
    assemble_hard_constraints,
    effective_allowed_edits,
)
from chips.compiler.governor import GovernorDecision, evaluate as governor_evaluate
from chips.compiler.ranker import rank_signals
from chips.compiler.reranker import rerank
from chips.compiler.retrieval import (
    candidate_file_selection_from_memories,
    candidate_file_paths_from_memories,
    retrieve_diffs,
    retrieve_file_signals,
    retrieve_memories,
    retrieve_related_tests,
)
from chips.compiler.structural import retrieve_structural
from chips.compiler.task_anchors import resolve_task_anchor_files, tiered_anchor_names
from chips.compiler.source_proof import current_clean_revision
from chips.harvester.embedding import TextEmbedder, embedding_space_identity
from chips.harvester.repository_scope import RepositoryScope
from chips.mcp.tools.runtime import probe_runtime
from chips.mcp.tools.workflow import probe_workflow
from chips.observability.metrics import (
    observe_brief_build,
    observe_governor_decision,
    observe_structural_retrieval,
)
from chips.observability.openinference import (
    ATTR_BRIEF_ID,
    ATTR_EMBEDDING_DIMENSIONS,
    ATTR_GOVERNOR_TRIGGERED,
    ATTR_LATENCY_MS,
    ATTR_RERANKER_INPUT_COUNT,
    ATTR_RERANKER_OUTPUT_COUNT,
    ATTR_RETRIEVER_DIFF_COUNT,
    ATTR_RETRIEVER_FILE_SIGNAL_COUNT,
    ATTR_RETRIEVER_MEMORY_COUNT,
    ATTR_RETRIEVER_STRUCTURAL_COUNT,
    ATTR_SCOPE,
    ATTR_TASK_KIND,
    ATTR_TENANT_ID,
    SpanKind,
)
from chips.observability.tracing import start_span

logger = logging.getLogger(__name__)

# L6 follow-up: probe_runtime()/probe_workflow() are synchronous network calls
# (1s/2s worst-case timeouts) that used to run on every build(). The module has
# no other async code, so a bare asyncio.gather at this one call site would mean
# wrapping two blocking (requests/psycopg) calls in a thread pool just to get
# concurrency for a single pair of calls — more moving parts than the problem
# warrants. A short TTL cache is the smaller, sync-shape-preserving fix: repeated
# build() calls within the window reuse the last probe result instead of
# re-probing. See docs/known_limitations.md L6.
_PROBE_CACHE_TTL_SECONDS = 30.0


def _memory_source_identity(memory: dict) -> str:
    """Stable identity for the same source fact across independent stores."""
    canonical = json.dumps(
        {
            "source": memory.get("source"),
            "evidence_refs": memory.get("evidence_refs") or [],
            "type": memory.get("type"),
            "scope": memory.get("scope"),
            "content": memory["content"],
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _structural_items_cover(items: list[dict], anchors: list[str]) -> bool:
    """Require a structural item that defines each resolved task anchor.

    F4: a substring of the rendered text is not coverage; ``get_user`` would be
    "covered" by ``get_user_by_id`` or by a mere call site. The defined name is
    the last segment of ``struct:<path>:<name>``. Names are compared exactly, so a
    qualified anchor (``Class.method``, ``Foo::bar``) against a bare item name, or
    the reverse, counts as not covered: it fails closed (no shortcut), never open.
    """
    defined = {
        str(item.get("item_id", "")).rsplit(":", 1)[-1]
        for item in items
        if str(item.get("item_id", "")).startswith("struct:")
    }
    return all(anchor in defined for anchor in anchors)


def _normalized_finding(kind: str, item: dict) -> dict:
    """Identity-bearing fields of a soft finding, for the stable ``find:`` content hash.

    Contract §A (LOCKED 2026-05-31): hash over identity fields only — volatile metrics
    (``severity``/``confidence``/missing-line counts) are excluded so re-tuning them does
    not mint a new ID. The ``kind`` discriminator keeps distinct kinds from colliding.
    Kept here (not in ``evidence.py``) so the pure ID module stays kind-agnostic.
    """
    if kind == "security":
        return {"kind": kind, "test_id": item.get("test_id", ""), "file": item.get("file", ""),
                "line": item.get("line", "?"), "message": item.get("message", "")}
    if kind == "dead_code":
        return {"kind": kind, "type": item.get("type", ""), "name": item.get("name", ""),
                "file": item.get("file", "")}
    if kind == "api_surface":
        return {"kind": kind, "change_type": item.get("change_type", ""),
                "symbol": item.get("symbol", ""), "details": item.get("details", "")}
    if kind == "clones":
        return {"kind": kind, "files": sorted([item.get("file_a", ""), item.get("file_b", "")]),
                "lines": item.get("lines", "?")}
    if kind == "type_errors":
        return {"kind": kind, "code": item.get("code", ""), "line": item.get("line", "?"),
                "message": item.get("message", "")}
    if kind == "fragility":
        return {
            "kind": kind,
            "matched_commits": sorted(item.get("matched_commits", [])),
            "reason": item.get("reason", ""),
        }
    # uncovered_changes is handled inline (its identity is the path string, not a dict).
    return {"kind": kind, **item}


def _soft(kind: str, item: dict, text: str) -> tuple[str, str]:
    """Pair a soft finding's stable ``find:`` ID with its rendered text."""
    return finding_evidence_id(_normalized_finding(kind, item)), text


def _apply_learning_adjustments(
    memories: list[dict], adjustments: dict[str, float]
) -> None:
    """Attach each memory's learning adjustment for the ranker — WITHOUT mutating
    ``confidence``.

    The adjustment biases *ranking* only: ``rank_signals`` adds ``learning_adjustment``
    to the semantic score. It must not touch ``confidence``, because (a) the governor
    reads ``confidence`` as a *pre-learning* retrieval signal (see ``governor.evaluate``)
    and a leaked adjustment can wrongly trip its short-circuit on the no-``similarity``
    fallback path, and (b) the ranker would then double-count the adjustment (``sem``
    falls back to the mutated confidence, then adds ``learning_adjustment`` again).
    """
    for memory in memories:
        memory["learning_adjustment"] = adjustments.get(str(memory.get("id", "")), 0.0)


def _extract_brief_signals(
    memories: list[dict],
) -> tuple[list[str], list[tuple[str, str]]]:
    """Extract hard_additions and soft_additions from structured_findings in memories.

    hard_additions: HIGH/MEDIUM security findings, architecture violations (plain text —
        these become ``hard_constraints``, not citable evidence, so they carry no ID).
    soft_additions: ``(find_id, text)`` pairs for dead code, API surface issues, clones,
        type errors, fragility, uncovered changes, and LOW security findings. The ID is the stable
        ``find:<content-hash>`` (contract §A), replacing the old positional ``finding:{i}``.

    structured_findings schema (produced by chips.harvester.findings.extract_findings):
      security: list[dict]  — sorted by severity desc
      dead_code: list[dict]
      api_surface: list[dict]
      architecture_violations: list[dict]
      clones: list[dict]
      type_errors: list[dict]
      semgrep: list[dict]
      ownership: dict
      fragility: dict
      uncovered_changes: dict[path, {changed_lines_missing, changed_lines_coverage_pct}]
    """
    hard_additions: list[str] = []
    soft_additions: list[tuple[str, str]] = []

    for memory in memories:
        findings = memory.get("structured_findings", {}) or {}

        # Security findings: HIGH/MEDIUM → hard, LOW → soft
        for item in findings.get("security", []):
            severity = (item.get("severity") or "").upper()
            test_id = item.get("test_id", "")
            message = item.get("message", "")
            line = item.get("line", "?")
            file_ = item.get("file", "")
            formatted = f"Security [{test_id}] {message} (line {line}, file {file_})"
            if severity in ("HIGH", "MEDIUM"):
                hard_additions.append(formatted)
            else:
                soft_additions.append(_soft("security", item, formatted))

        # Architecture violations → hard
        for item in findings.get("architecture_violations", []):
            contract = item.get("contract", "")
            message = item.get("message", "")
            hard_additions.append(f"Architecture violation [{contract}]: {message}")

        # Dead code → soft
        for item in findings.get("dead_code", []):
            kind = item.get("type", "")
            name = item.get("name", "")
            file_ = item.get("file", "")
            confidence = item.get("confidence", "?")
            soft_additions.append(_soft(
                "dead_code", item,
                f"Dead code: {kind} '{name}' in {file_} (confidence {confidence}%)",
            ))

        # API surface → soft
        for item in findings.get("api_surface", []):
            change_type = item.get("change_type", "")
            symbol = item.get("symbol", "")
            details = item.get("details", "")
            soft_additions.append(_soft(
                "api_surface", item, f"API issue [{change_type}]: {symbol} — {details}",
            ))

        # Clones → soft
        for item in findings.get("clones", []):
            lines = item.get("lines", "?")
            file_a = item.get("file_a", "")
            file_b = item.get("file_b", "")
            soft_additions.append(_soft(
                "clones", item,
                f"Code clone: {lines} lines duplicated between {file_a} and {file_b}",
            ))

        # Type errors → soft
        for item in findings.get("type_errors", []):
            code = item.get("code", "")
            line = item.get("line", "?")
            message = item.get("message", "")
            soft_additions.append(_soft(
                "type_errors", item, f"Type error [{code}] line {line}: {message}",
            ))

        # Fragility → soft
        fragility = findings.get("fragility")
        if fragility:
            history_count = fragility.get("history_count", 0)
            matched_commits = sorted(fragility.get("matched_commits", []))
            commit_text = ", ".join(matched_commits) if matched_commits else "no linked commits"
            soft_additions.append(_soft(
                "fragility",
                fragility,
                f"Fragility: {history_count} prior defect-linked fixes touch this area ({commit_text})",
            ))

        # Uncovered changes: dict[path → info] → soft. Identity is the path string, so
        # the ID is built inline rather than through the dict-typed _normalized_finding.
        for path, info in findings.get("uncovered_changes", {}).items():
            basename = os.path.basename(path)
            missing = info.get("changed_lines_missing", "?")
            find_id = finding_evidence_id({"kind": "uncovered_changes", "path": path})
            soft_additions.append((
                find_id,
                f"Uncovered changes in {basename}: {missing} changed lines have no tests",
            ))

    return hard_additions, soft_additions


@dataclass
class _Retrieval:
    """Outputs of the retrieval phase (the RETRIEVER span block)."""
    memories: list[dict]
    file_signals: list[dict]
    file_signals_status: SourceStatus
    diffs: list[dict]
    structural_items: list[dict]
    governor: GovernorDecision
    file_selection: FileSelection = field(
        default_factory=lambda: FileSelection(
            origin=FileSelectionOrigin.UNAVAILABLE,
            repository_id=None,
            candidate_limit=None,
            items=(),
        )
    )
    related_tests: list[str] = field(default_factory=list)
    related_tests_status: SourceStatus = field(
        default_factory=lambda: SourceStatus(
            status="not_provided",
            detail="no selected files for test association",
        )
    )


@dataclass
class _Assembly:
    """Outputs of the rank/assemble phase (probes, ranking, policy, soft items)."""
    runtime_status: SourceStatus
    workflow_status: SourceStatus
    ranked: list
    learned: list
    hard_constraints: list[str]
    forbidden_edits: list[str]
    allowed_edits: list[str]
    soft_items: list[SoftContextItem]


def _retrieved_items_from_retrieval(
    *,
    memories: list[dict],
    diffs: list[dict],
    file_signals: list[dict],
    structural_items: Sequence[dict] = (),
    related_tests: Sequence[object] = (),
) -> RetrievedItems:
    """Project only actually retrieved source records into the public brief."""
    file_paths = list(
        dict.fromkeys(
            file_path
            for signal in file_signals
            if isinstance(file_path := signal.get("file_path"), str) and file_path
        )
    )
    structural_ids = list(
        dict.fromkeys(
            item_id
            for item in structural_items
            if isinstance(item_id := item.get("item_id"), str) and item_id
        )
    )
    test_paths = list(
        dict.fromkeys(
            path for path in related_tests if isinstance(path, str) and path
        )
    )
    return RetrievedItems(
        memories=memories,
        files=file_paths,
        symbols=structural_ids,
        tests=test_paths,
        diffs=diffs,
    )


class BriefBuilder:
    def __init__(
        self,
        conn: psycopg.Connection,
        embedder: TextEmbedder,
        compressor: OllamaCompressor,
        policy_loader: PolicyLoader | None = None,
        repository_scope: RepositoryScope | None = None,
    ) -> None:
        self._conn = conn
        self._embedder = embedder
        self._compressor = compressor
        self._policy_loader = policy_loader
        self._repository_scope = repository_scope
        self._runtime_probe_cache: tuple[float, SourceStatus] | None = None
        self._workflow_probe_cache: tuple[float, SourceStatus] | None = None

    def build(
        self,
        task: str,
        scope: str | None = None,
        files: list[str] | None = None,
        tenant_id: str | None = None,
        repo_root: Path | None = None,
        allow_live_probes: bool = True,
        include_compressed_context: bool = True,
    ) -> ContextBrief:
        from chips.tenant import require_tenant
        require_tenant(tenant_id)

        start = time.monotonic()

        with start_span(
            "chips.compile.brief",
            kind=SpanKind.CHAIN,
            **{ATTR_SCOPE: scope, ATTR_TENANT_ID: tenant_id},
        ) as root_span:
            task_kind = classify_task(task)

            embedding = self._embed(task)

            retrieval = self._retrieve(
                embedding,
                scope,
                files,
                tenant_id,
                repo_root=repo_root,
                task=task,
            )
            memories = retrieval.memories
            file_signals_status = retrieval.file_signals_status
            diffs = retrieval.diffs
            governor = retrieval.governor

            assembly = self._rank_and_assemble(
                scope,
                tenant_id,
                retrieval,
                allow_live_probes=allow_live_probes,
            )
            runtime_status = assembly.runtime_status
            workflow_status = assembly.workflow_status
            ranked = assembly.ranked
            learned = assembly.learned
            hard_constraints = assembly.hard_constraints
            forbidden_edits = assembly.forbidden_edits
            allowed_edits = assembly.allowed_edits
            soft_items = assembly.soft_items

            # Rerank soft items using cross-encoder so query-item relevance beats raw scores.
            ranked, soft_items = self._rerank(task, ranked, soft_items)

            compressed, compression_trace = (
                self._compress(task, hard_constraints, soft_items)
                if include_compressed_context else ("", {})
            )

            latency_ms = int((time.monotonic() - start) * 1000)
            brief_id = uuid.uuid4()
            generated_at = datetime.now(timezone.utc)

            if root_span is not None:
                root_span.set_attribute(ATTR_TASK_KIND, str(task_kind))
                root_span.set_attribute(ATTR_BRIEF_ID, str(brief_id))
                root_span.set_attribute(ATTR_LATENCY_MS, latency_ms)
                root_span.set_attribute(ATTR_GOVERNOR_TRIGGERED, governor.triggered)

            # Phase 1 (§I.5): project the assembled constraints + soft items into a typed,
            # stable-ID EvidenceBundle (bundle_id == brief_id). Findings already carry their
            # find:<hash> IDs; constraints become the contradiction layer.
            evidence_bundle = assemble_evidence_bundle(brief_id, learned, soft_items)

            brief = ContextBrief(
                brief_id=brief_id,
                task=task,
                scope=scope,
                generated_at=generated_at,
                latency_ms=latency_ms,
                task_kind=str(task_kind),
                retrieved=_retrieved_items_from_retrieval(
                    memories=memories,
                    diffs=diffs,
                    file_signals=retrieval.file_signals,
                    structural_items=retrieval.structural_items,
                    related_tests=retrieval.related_tests,
                ),
                ranked_signals=ranked,
                hard_constraints=hard_constraints,
                compressed_context=compressed,
                tenant_id=tenant_id,
                data_sources={
                    "file_signals": file_signals_status,
                    "related_tests": retrieval.related_tests_status,
                    "runtime": runtime_status,
                    "workflow": workflow_status,
                },
                compression_trace=compression_trace,
                forbidden_edits=forbidden_edits,
                allowed_edits=allowed_edits,
                governor_decision={
                    "triggered": governor.triggered,
                    "mean_confidence": governor.mean_confidence,
                    "item_count": governor.item_count,
                    "skipped_sources": governor.skipped_sources,
                    "reason": governor.reason,
                },
                file_selection=retrieval.file_selection,
                evidence_bundle=evidence_bundle,
            )

            self._persist(brief)
            observe_brief_build(status="success", latency_ms=latency_ms)
            return brief

    def build_and_log(
        self,
        task: str,
        scope: str | None = None,
        files: list[str] | None = None,
        tenant_id: str | None = None,
        repo_root: Path | None = None,
        allow_live_probes: bool = True,
        include_compressed_context: bool = True,
    ) -> ContextBrief:
        """Build a brief and append its Foundation decision row (one per brief).

        The single logging chokepoint for production callers (both MCP entry
        points), kept *beside* ``build`` rather than inside it so ``build`` stays
        a pure, DB-side-effect-free unit. ``build`` = brief only; ``build_and_log``
        = brief + decision record (log-count == brief-count).
        """
        brief = self.build(
            task,
            scope=scope,
            files=files,
            tenant_id=tenant_id,
            repo_root=repo_root,
            allow_live_probes=allow_live_probes,
            include_compressed_context=include_compressed_context,
        )
        record_brief_decision(self._conn, brief, files=files)
        return brief

    # ── build() phases (extracted strangler-fig; behavior-preserving) ─────────

    def _embed(self, task: str) -> list[float]:
        with start_span("chips.embed.task", kind=SpanKind.EMBEDDING) as embed_span:
            embedding = self._embedder.embed(task)
            if embed_span is not None:
                embed_span.set_attribute(ATTR_EMBEDDING_DIMENSIONS, len(embedding))
        return embedding

    def _retrieve(
        self,
        embedding: list[float],
        scope: str | None,
        files: list[str] | None,
        tenant_id: str | None,
        repo_root: Path | None = None,
        task: str | None = None,
    ) -> _Retrieval:
        learning = BriefLearningService(self._conn)
        adjustments = learning.load_adjustments(tenant_id=tenant_id)

        with start_span("chips.retrieve", kind=SpanKind.RETRIEVER) as retrieve_span:
            source_root = repo_root or (
                Path(os.environ["CHIPS_REPO_ROOT"])
                if os.environ.get("CHIPS_REPO_ROOT") else None
            )
            memories = retrieve_memories(
                self._conn,
                embedding,
                scope=scope,
                tenant_id=tenant_id,
                embedding_space=(
                    embedding_space_identity(self._embedder)
                    if hasattr(self, "_embedder")
                    else None
                ),
            )
            _apply_learning_adjustments(memories, adjustments)

            # Governor: high-confidence memories may skip secondary sources only when
            # explicit current-source task anchors are structurally covered.
            governor = governor_evaluate(memories)

            # A high-level task has no caller-selected paths. Seed candidates from
            # semantically retrieved historical commits, then verify them with raw Git signals.
            repository_scope = getattr(self, "_repository_scope", None)
            # A3: one clean-revision check per distinct file set in this build.
            clean_revisions: dict[tuple[str, ...], str | None] = {}

            def clean_revision(paths: Sequence[str]) -> str | None:
                key = tuple(paths)
                if key not in clean_revisions:
                    clean_revisions[key] = (
                        current_clean_revision(source_root, list(key))
                        if source_root is not None else None
                    )
                return clean_revisions[key]

            if files:
                source_revision = clean_revision([
                    item.path for item in explicit_file_selection(files, repository_id=None).items
                ])
                file_selection = explicit_file_selection(
                    files,
                    repository_id=(repository_scope.repository_id if repository_scope else None),
                    source_commit_ids=(source_revision,) if source_revision else (),
                )
                effective_files = [item.path for item in file_selection.items]
            elif repository_scope is not None:
                file_selection = candidate_file_selection_from_memories(
                    self._conn,
                    memories,
                    repository_scope=repository_scope,
                )
                effective_files = [item.path for item in file_selection.items]
            else:
                effective_files = candidate_file_paths_from_memories(self._conn, memories)
                file_selection = FileSelection(
                    origin=FileSelectionOrigin.UNAVAILABLE,
                    repository_id=None,
                    candidate_limit=None,
                    items=(),
                )

            task_anchor_names: list[str] = []
            if governor.triggered and files is None and task:
                anchor_repo_root = repo_root or Path(
                    os.environ.get("CHIPS_REPO_ROOT", Path.cwd())
                )
                resolution = resolve_task_anchor_files(task, repo_root=anchor_repo_root)
                task_anchor_names = list(resolution.symbol_names)
                for path in resolution.paths:
                    if path not in effective_files:
                        effective_files.append(path)

            # Caller-selected files already fix the search scope. Prefer exact
            # symbol names appearing in the task over the first declarations in
            # each file; the AST layer ignores names that are not real symbols.
            structural_anchor_names = task_anchor_names
            if files and task:
                # A2: code-shaped terms when the task has any, so plain words
                # like "run" or "main" cannot outrank a symbol the task names.
                structural_anchor_names = tiered_anchor_names(task)

            # Structural retrieval remains available under a governor shortcut so
            # current-source anchors can prove the shortcut is safe.
            structural_items: list[dict] = []
            if effective_files:
                try:
                    if structural_anchor_names:
                        structural_items = retrieve_structural(
                            effective_files,
                            base_path=source_root,
                            anchor_names=structural_anchor_names,
                        )
                    if not structural_items and structural_anchor_names != task_anchor_names:
                        # Task words named no real symbol; keep the pre-existing
                        # resolved-anchor / first-declarations behaviour.
                        structural_items = (
                            retrieve_structural(
                                effective_files,
                                base_path=source_root,
                                anchor_names=task_anchor_names,
                            )
                            if task_anchor_names
                            else retrieve_structural(effective_files, base_path=source_root)
                        )
                    elif not structural_anchor_names:
                        structural_items = retrieve_structural(
                            effective_files,
                            base_path=source_root,
                        )
                    observe_structural_retrieval(status="success")
                    source_revision = clean_revision(effective_files)
                    if source_revision:
                        for item in structural_items:
                            item["source_revision"] = source_revision
                except Exception as exc:
                    logger.warning("structural retrieval failed: %s", exc)
                    observe_structural_retrieval(status="error")
            else:
                observe_structural_retrieval(status="skipped")

            if task_anchor_names and not _structural_items_cover(
                structural_items, task_anchor_names
            ):
                governor = GovernorDecision(
                    triggered=False,
                    mean_confidence=governor.mean_confidence,
                    item_count=governor.item_count,
                    reason=(
                        f"{governor.reason}; current-source task anchors lack "
                        "lossless structural coverage"
                    ),
                )
            observe_governor_decision(triggered=governor.triggered)

            # A governor shortcut only removes broad diff retrieval. File signals and
            # related tests are the evidence chain that makes selected paths actionable.
            file_signals = retrieve_file_signals(
                self._conn, effective_files, tenant_id=tenant_id
            )
            if not effective_files:
                if file_selection.rejected_candidate_count:
                    file_signals_status = SourceStatus(
                        status="unavailable",
                        detail=(
                            f"{file_selection.rejected_candidate_count} inferred "
                            "candidate paths rejected as unsafe"
                        ),
                    )
                else:
                    file_signals_status = SourceStatus(
                        status="not_provided",
                        detail="no caller-supplied files or inferred candidates",
                    )
            elif file_signals:
                file_signals_status = SourceStatus(status="available")
            else:
                file_signals_status = SourceStatus(status="unavailable")

            if effective_files:
                related_tests = retrieve_related_tests(
                    self._conn, effective_files, tenant_id=tenant_id
                )
                related_tests_status = SourceStatus(
                    status="available" if related_tests else "unavailable"
                )
            else:
                related_tests = []
                related_tests_status = SourceStatus(
                    status="not_provided",
                    detail="no selected files for test association",
                )

            diffs = (
                []
                if governor.triggered
                else retrieve_diffs(self._conn, scope=scope, tenant_id=tenant_id)
            )

            if retrieve_span is not None:
                retrieve_span.set_attribute(ATTR_RETRIEVER_MEMORY_COUNT, len(memories))
                retrieve_span.set_attribute(ATTR_RETRIEVER_DIFF_COUNT, len(diffs))
                retrieve_span.set_attribute(
                    ATTR_RETRIEVER_FILE_SIGNAL_COUNT, len(file_signals)
                )
                retrieve_span.set_attribute(
                    ATTR_RETRIEVER_STRUCTURAL_COUNT, len(structural_items)
                )

        return _Retrieval(
            memories=memories,
            file_signals=file_signals,
            file_signals_status=file_signals_status,
            diffs=diffs,
            structural_items=structural_items,
            governor=governor,
            file_selection=file_selection,
            related_tests=related_tests,
            related_tests_status=related_tests_status,
        )

    def _probe_cached(self, cache_attr: str, probe_fn) -> SourceStatus:
        """Reuse a probe result for ``_PROBE_CACHE_TTL_SECONDS`` instead of re-probing.

        L6: avoids paying the probe's network timeout on every ``build()`` call
        when calls arrive faster than the source's staleness tolerance.
        """
        cached = getattr(self, cache_attr)
        now = time.monotonic()
        if cached is not None:
            cached_at, status = cached
            if now - cached_at < _PROBE_CACHE_TTL_SECONDS:
                return status
        status = probe_fn()
        setattr(self, cache_attr, (now, status))
        return status

    def _rank_and_assemble(
        self,
        scope: str | None,
        tenant_id: str | None,
        retrieval: _Retrieval,
        *,
        allow_live_probes: bool = True,
    ) -> _Assembly:
        memories = retrieval.memories
        file_signals = retrieval.file_signals
        diffs = retrieval.diffs
        structural_items = retrieval.structural_items

        if allow_live_probes:
            runtime_status = self._probe_cached("_runtime_probe_cache", probe_runtime)
            if runtime_status.status == "error":
                logger.warning("runtime source probe failed: %s", runtime_status.detail)

            workflow_status = self._probe_cached("_workflow_probe_cache", probe_workflow)
            if workflow_status.status == "error":
                logger.warning("workflow source probe failed: %s", workflow_status.detail)
        else:
            replay_detail = "disabled for historical replay"
            runtime_status = SourceStatus(status="not_configured", detail=replay_detail)
            workflow_status = SourceStatus(status="not_configured", detail=replay_detail)

        ranked = rank_signals(memories, file_signals, diffs=diffs)

        # Static policy layer
        policy_forbidden: list[str] = []
        policy_required: list[str] = []
        if self._policy_loader is not None:
            for policy in self._policy_loader.for_scope(scope):
                policy_forbidden.extend(policy.forbidden)
                policy_required.extend(policy.required)

        # Dynamic policy layer: learned anti-regression / declared constraints for scope.
        learned = ConstraintRepository(self._conn).for_scope(scope, tenant_id=tenant_id)

        # Hard constraints in locked precedence order (learned forbidden, policy
        # forbidden, learned invariant, memory invariants, learned known_issue,
        # findings). forbidden_edits stays strictly prohibitive; a forbidden/invariant
        # constraint overrides a conflicting allowed edit (restrictive wins).
        memory_constraints = [
            m["content"] for m in memories
            if m.get("type") in ("invariant", "contract")
        ]
        hard_additions, soft_additions = _extract_brief_signals(memories)
        hard_constraints = assemble_hard_constraints(
            learned,
            policy_forbidden=policy_forbidden,
            memory_invariants=memory_constraints,
            hard_additions=hard_additions,
        )
        forbidden_edits = assemble_forbidden_edits(learned, policy_forbidden)
        allowed_edits = effective_allowed_edits(policy_required, learned)

        # Build scored soft items then sort by relevance before compression.
        score_by_id: dict[str, float] = {s.item_id: s.score for s in ranked}
        soft_items: list[SoftContextItem] = []
        memory_identities: set[str] = set()
        for m in memories:
            if m.get("type") not in ("invariant", "contract"):
                # S2: rows holding the same source fact share one identity;
                # keep the first (highest-ranked) and drop the copies.
                identity = _memory_source_identity(m)
                if identity in memory_identities:
                    continue
                memory_identities.add(identity)
                source = m.get("source")
                evidence_refs = m.get("evidence_refs") or []
                soft_items.append(
                    SoftContextItem(
                        item_id=identity,
                        category="memory",
                        text=m["content"],
                        score=score_by_id.get(str(m.get("id", "")), 0.0),
                        refs={
                            "memory_id": str(m.get("id", "")),
                            "source": source,
                            "evidence_refs": evidence_refs,
                        },
                    )
                )
        for d in diffs:
            sha = str(d.get("sha", ""))
            soft_items.append(
                SoftContextItem(
                    item_id=sha,
                    category="diff",
                    text=f"Commit {sha[:8]}: {d['message']}",
                    score=score_by_id.get(sha, 0.0),
                )
            )
        # File signals (#2): retrieved + ranked above; inject so the paid cost reaches
        # the brief body. category="file" is intentionally NOT a citable EvidenceKind, so
        # assemble_evidence_bundle skips these — they inform context, not hypotheses.
        for sig in file_signals:
            file_path = sig["file_path"]
            soft_items.append(
                SoftContextItem(
                    item_id=file_path,
                    category="file",
                    text=(
                        f"File {file_path}: churn={sig.get('churn_score')}, "
                        f"fragility={sig.get('fragility')}, "
                        f"failures={sig.get('failure_count')}"
                    ),
                    score=score_by_id.get(file_path, 0.0),
                )
            )
        for find_id, text in soft_additions:
            soft_items.append(
                SoftContextItem(
                    item_id=find_id,
                    category="finding",
                    text=text,
                    score=0.0,
                )
            )
        for s in structural_items:
            source_quote = s.get("source_quote")
            source_revision = s.get("source_revision")
            source_refs = (
                {"evidence_refs": [{
                    "revision": source_revision,
                    "path": s["file"],
                    "start_line": s["start_line"],
                    "end_line": s["end_line"],
                    "quote": source_quote,
                }]}
                if isinstance(source_quote, str) and isinstance(source_revision, str)
                else {}
            )
            soft_items.append(
                SoftContextItem(
                    item_id=s["item_id"],
                    category="structural",
                    text=source_quote if source_refs and isinstance(source_quote, str) else s["text"],
                    score=0.0,
                    refs=source_refs,
                )
            )
        soft_items.sort(key=lambda item: (-item.score, item.item_id))

        return _Assembly(
            runtime_status=runtime_status,
            workflow_status=workflow_status,
            ranked=ranked,
            learned=learned,
            hard_constraints=hard_constraints,
            forbidden_edits=forbidden_edits,
            allowed_edits=allowed_edits,
            soft_items=soft_items,
        )

    def _rerank(
        self, task: str, ranked: list, soft_items: list[SoftContextItem]
    ) -> tuple[list, list[SoftContextItem]]:
        with start_span("chips.rerank", kind=SpanKind.RERANKER) as rerank_span:
            rerank_input_count = len(ranked) + len(soft_items)
            ranked, soft_items = rerank(task, ranked, soft_items)
            if rerank_span is not None:
                rerank_span.set_attribute(ATTR_RERANKER_INPUT_COUNT, rerank_input_count)
                rerank_span.set_attribute(
                    ATTR_RERANKER_OUTPUT_COUNT, len(ranked) + len(soft_items)
                )
        return ranked, soft_items

    def _compress(
        self, task: str, hard_constraints: list[str], soft_items: list[SoftContextItem]
    ) -> tuple[str, dict]:
        with start_span("chips.compress", kind=SpanKind.TOOL):
            return self._compressor.compress_with_trace(hard_constraints, soft_items, task)

    def _persist(self, brief: ContextBrief) -> None:
        # Serialize the complete audit artifact before mutating the database.
        brief_snapshot_json = json.dumps(
            context_brief_to_snapshot(brief),
            sort_keys=True,
            separators=(",", ":"),
        )
        data_sources_json = json.dumps({
            k: {
                "status": v.status,
                "detail": v.detail,
                "checked_at": v.checked_at.isoformat() if v.checked_at else None,
            }
            for k, v in brief.data_sources.items()
        })
        ranked_signals_json = json.dumps([
            {
                "item_id": s.item_id,
                "item_type": s.item_type,
                "score": s.score,
                "signal_breakdown": s.signal_breakdown,
            }
            for s in brief.ranked_signals
        ])
        evidence_bundle_json = (
            json.dumps(evidence_bundle_to_payload(brief.evidence_bundle))
            if brief.evidence_bundle is not None
            else None
        )
        self._conn.execute(
            """
            INSERT INTO cortex_briefs (
                brief_id, task, scope, generated_at, latency_ms,
                retrieved_memories, retrieved_diffs, compressed_context, hard_constraints,
                tenant_id, data_sources, ranked_signals, compression_trace, evidence_bundle,
                brief_snapshot
            ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s::jsonb, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb)
            """,
            (
                str(brief.brief_id),
                brief.task,
                brief.scope,
                brief.generated_at,
                brief.latency_ms,
                json.dumps(brief.retrieved.memories),
                json.dumps(brief.retrieved.diffs),
                brief.compressed_context,
                json.dumps(brief.hard_constraints),
                brief.tenant_id,
                data_sources_json,
                ranked_signals_json,
                json.dumps(brief.compression_trace),
                evidence_bundle_json,
                brief_snapshot_json,
            ),
        )
        self._conn.commit()
