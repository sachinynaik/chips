from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal
from uuid import UUID

from chips.compiler.file_selection import FileSelection, FileSelectionOrigin


@dataclass
class RankedSignal:
    item_id: str
    item_type: str
    score: float
    signal_breakdown: dict


@dataclass
class RetrievedItems:
    memories: list[dict] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    symbols: list[str] = field(default_factory=list)
    traces: list[dict] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    diffs: list[dict] = field(default_factory=list)


@dataclass
class SourceStatus:
    status: Literal["not_provided", "not_configured", "available", "unavailable", "error"]
    detail: str = ""
    checked_at: datetime | None = None


@dataclass(frozen=True)
class SoftContextItem:
    item_id: str
    category: Literal["memory", "diff", "finding", "file", "structural", "generic"]
    text: str
    score: float = 0.0
    refs: dict = field(default_factory=dict)


@dataclass
class ContextBrief:
    brief_id: UUID
    task: str
    scope: str | None
    generated_at: datetime
    latency_ms: int
    task_kind: str
    retrieved: RetrievedItems
    ranked_signals: list[RankedSignal]
    hard_constraints: list[str]
    compressed_context: str
    # tenant_id=None: single-tenant/dev mode only. Production callers must pass a value.
    tenant_id: str | None = None
    data_sources: dict[str, SourceStatus] = field(default_factory=dict)
    schema_version: int = 1
    compression_trace: dict[str, list[str]] = field(default_factory=dict)
    forbidden_edits: list[str] = field(default_factory=list)
    allowed_edits: list[str] = field(default_factory=list)
    governor_decision: dict = field(default_factory=dict)
    file_selection: FileSelection = field(
        default_factory=lambda: FileSelection(
            origin=FileSelectionOrigin.UNAVAILABLE,
            repository_id=None,
            candidate_limit=None,
            items=(),
        )
    )
    # Phase 1 (§B/§I.5): typed, stable-ID projection of this brief's signals. A
    # re-derivable projection — not persisted to cortex_briefs (no §H column).
    evidence_bundle: "EvidenceBundle | None" = None


# ── Phase 1: evidence-ranked hypotheses ──────────────────────────────────────
# Contract: docs/27_05_phase1_evidence_hypotheses_contract.md

EvidenceKind = Literal[
    "constraint", "memory", "diff", "finding", "structural", "workflow", "rule", "span"
]
ConstraintKind = Literal["forbidden", "invariant", "known_issue"]


@dataclass(frozen=True)
class EvidenceItem:
    """A single citable evidence item with a stable, content-derived ID.

    For constraints, ``constraint_kind`` and ``target`` are first-class (never
    render-only): contradiction scoring reads them directly. ``target`` keys:
    {path?, symbol?, workflow_step?, rule_id?}.
    """
    evidence_id: str            # "<kind>:<natural-key>" — stable across compiles
    kind: EvidenceKind
    label: str                  # compact, stable — for logs / UI / write-back review
    text: str                   # full agent-readable content
    weight: float = 0.0         # ranker score; constraints carry authority weight 1.0
    constraint_kind: ConstraintKind | None = None  # set iff kind == "constraint"
    target: dict = field(default_factory=dict)
    refs: dict = field(default_factory=dict)


@dataclass(frozen=True)
class EvidenceBundle:
    """Typed, stable-ID projection of a brief's signals.

    Two lists, deliberately: ``constraints`` is the non-negotiable layer that
    contradiction is scored against; ``evidence`` is the citable soft pool.
    """
    bundle_id: UUID                                   # == brief_id
    constraints: list[EvidenceItem] = field(default_factory=list)
    evidence: list[EvidenceItem] = field(default_factory=list)

    def by_id(self, evidence_id: str) -> EvidenceItem | None:
        for item in (*self.constraints, *self.evidence):
            if item.evidence_id == evidence_id:
                return item
        return None

    def constraint_by_id(self, evidence_id: str) -> EvidenceItem | None:
        for item in self.constraints:
            if item.evidence_id == evidence_id:
                return item
        return None


@dataclass(frozen=True)
class Hypothesis:
    """A bug hypothesis emitted by the agent. ``rank_hint`` is advisory only and
    never enters the deterministic score. ``touched_paths``/``touched_symbols``/
    ``declared_violations`` make contradiction scoring deterministic.
    """
    hypothesis_id: str
    claim: str
    mechanism: str
    cited_evidence: list[str] = field(default_factory=list)
    touched_paths: list[str] = field(default_factory=list)
    touched_symbols: list[str] = field(default_factory=list)
    declared_violations: list[str] = field(default_factory=list)  # constraint IDs only
    predicted_checks: list[str] = field(default_factory=list)
    rank_hint: float | None = None


@dataclass(frozen=True)
class ConstraintCandidate:
    """Review-queue payload for a pruned-wrong / rejected hypothesis. NOT an active
    cortex_constraints row until promoted (manually) via cortex_add_constraint.
    """
    claim: str
    mechanism: str
    cited_evidence: list[str]
    source_brief_id: UUID
    source_hypothesis_id: str
    tenant_id: str | None
    scope: str | None
    proposed_kind: ConstraintKind = "known_issue"
    proposed_target: dict = field(default_factory=dict)
    source_brief_outcome_id: UUID | None = None


@dataclass(frozen=True)
class QueuedConstraintCandidate:
    id: UUID
    tenant_id: str | None
    scope: str | None
    claim: str
    mechanism: str
    cited_evidence: list[str]
    source_brief_id: UUID
    source_hypothesis_id: str
    proposed_kind: ConstraintKind
    proposed_target: dict = field(default_factory=dict)
    status: str = "pending"
    promoted_constraint_id: UUID | None = None
    created_at: datetime | None = None
    reviewed_at: datetime | None = None
    source_verifier_outcome: dict | None = None
    source_brief_outcome_id: UUID | None = None


@dataclass(frozen=True)
class Constraint:
    """A cortex_constraints row: a durable, scoped policy artifact (Phase 0).

    The dynamic policy layer beside the static PolicyLoader. ``scope_pattern`` is
    '*' (global within tenant) or an exact scope, mirroring PolicyLoader.for_scope.
    """
    id: UUID
    tenant_id: str | None
    scope_pattern: str
    kind: ConstraintKind
    text: str
    reason: str | None = None
    source_kind: str | None = None
    source_ref: str | None = None
    target: dict = field(default_factory=dict)
    status: str = "active"
    created_at: datetime | None = None


@dataclass(frozen=True)
class QueuedConstraintRetireSuggestion:
    id: UUID
    tenant_id: str | None
    constraint_id: UUID
    source_brief_outcome_id: UUID
    source_brief_id: UUID
    accepted_hypothesis_id: str | None = None
    status: str = "pending"
    created_at: datetime | None = None
    reviewed_at: datetime | None = None
    constraint_kind: ConstraintKind | None = None
    constraint_text: str | None = None
    constraint_target: dict = field(default_factory=dict)
    source_verifier_outcome: dict | None = None


@dataclass(frozen=True)
class DecisionLogEntry:
    """A cortex_decision_log row: one policy decision per brief (Foundation).

    Foundation captures context/action/propensity/policy_version/evidence/latency
    with a versioned feature schema. The reward-consuming fields (feedback,
    verifier_outcome, downstream_success, composite_reward) stay None until the
    Activation phase (Phase-3 verifier). Governed by docs/02_06_execution_ledger.md.
    """
    id: UUID
    brief_id: UUID
    feature_schema_version: str
    policy_version: str
    tenant_id: str | None = None
    scope: str | None = None
    context_features: dict = field(default_factory=dict)
    action: dict = field(default_factory=dict)
    propensity: float | None = None
    evidence_used: list = field(default_factory=list)
    latency_ms: int | None = None
    feedback: dict | None = None
    verifier_outcome: dict | None = None
    downstream_success: dict | None = None
    composite_reward: float | None = None
    created_at: datetime | None = None


BriefReviewVerdict = Literal["useful", "needs_revision", "unsafe"]


@dataclass(frozen=True)
class BriefReview:
    """An advisory quality review of a compiled brief.

    Reviews are intentionally separate from verifier outcomes and constraints.
    They may guide future retrieval evaluation, but cannot accept/reject a
    change or mutate policy by themselves.
    """

    brief_id: UUID
    reviewer: str
    verdict: BriefReviewVerdict
    relevance: int
    completeness: int
    clarity: int
    constraint_safety: int
    cited_evidence_ids: tuple[str, ...] = ()
    findings: tuple[str, ...] = ()
    note: str | None = None

    def __post_init__(self) -> None:
        if not self.reviewer.strip():
            raise ValueError("reviewer must not be empty")
        if self.verdict not in {"useful", "needs_revision", "unsafe"}:
            raise ValueError(f"unsupported review verdict: {self.verdict!r}")
        for field_name, value in (
            ("relevance", self.relevance),
            ("completeness", self.completeness),
            ("clarity", self.clarity),
            ("constraint_safety", self.constraint_safety),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5:
                raise ValueError(f"{field_name} must be an integer from 1 to 5")
        if any(not evidence_id.strip() for evidence_id in self.cited_evidence_ids):
            raise ValueError("cited evidence IDs must not be empty")
        if len(set(self.cited_evidence_ids)) != len(self.cited_evidence_ids):
            raise ValueError("cited evidence IDs must be unique")
        if any(not finding.strip() for finding in self.findings):
            raise ValueError("findings must not contain empty values")
        if self.verdict != "useful" and not self.findings:
            raise ValueError("non-useful reviews must explain their findings")

    @property
    def quality_score(self) -> float:
        """Arithmetic mean for display only; never an execution verdict."""
        return (
            self.relevance
            + self.completeness
            + self.clarity
            + self.constraint_safety
        ) / 4
