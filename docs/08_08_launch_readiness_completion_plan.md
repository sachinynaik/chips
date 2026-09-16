# CHIPS Launch Readiness Completion Plan

Last updated: 2026-08-09
Status: Execution authority for launch readiness work
Reading rule: treat every item as one of `implemented`, `in progress`, `planned`, `blocked`, or `deferred`. Nothing is implicitly shipped.

## 1. Purpose

This document is the full-scope execution plan to take CHIPS to launch readiness without shrinking the product vision. It replaces vague roadmap language with hard state, explicit proof requirements, and adversarial sequencing.

The core principle is simple:

- keep full scope
- reduce speculation
- convert hidden dependencies into named gates
- keep building when a dependency is unavailable by isolating it, documenting it, and continuing on adjacent code

## 2. Current Truth

### 2.1 Implemented enough to count as real

- Compiler foundations exist: briefs, retrieval, reranking, compression, structural retrieval, governor, policies, anti-regression substrate pieces, evidence and hypothesis primitives.
- Harvester signal vertical exists in Postgres: co-change, entropy, defect corpus/history, fragility, yield, read-only assay foundations.
- Harvester truth and run-state status are now partially operator-visible: CHIPS can report latest ingested harvester truth, freshness derived from the latest ingested commit timestamp, persisted run-state-based `live` / `stale` / `degraded` / `replaying` / `blocked` liveness/state inferred from recorded harvester status, plus deterministic operator recovery hints. Those richer states are now representable and surfaceable when recorded, but independent OS-level process presence, full replay proof, and an end-to-end replay controller still remain unproven.
- Learning and anti-regression loop foundations exist: outcomes, accepted-hypothesis-aware memory reinforcement, accepted-only retire enqueue, accepted-outcome provenance enforcement for resolved constraints, pending-only retire review semantics, fail-closed retire review on non-ready suggestions, verifier-backed retire-readiness surfacing for operator review, pending-only readiness breakdowns and actionability counts for queue triage, deterministic triage recommendations from queue state, explicit workflow-budget summaries with operator decision-latency targets, candidate-promotion readiness surfacing, and fail-closed blocking of candidate promotion on explicit contrary verifier evidence.
- Observability foundations exist: decision log, span emission, normalization contract, bodyless renderer spike, build decomposition.
- Docs and design control plane exist: execution ledger, launch-plan family, implementation tracking, known limitations.

### 2.2 Not implemented enough to claim launch

- No end-to-end verifier-controlled loop proving that CHIPS prevents repeat mistakes in production-like conditions.
- No fully operationalized harvester freshness/status surface proving replay integrity, stale-state handling, and stronger-than-heartbeat daemon liveness to operators end to end.
- No production-grade auth and tenant hardening closure across every entrypoint and persistence path.
- No final launch-grade control surface proving every MCP tool and runtime capability is safe, observable, and supportable.
- No complete launch bundle proving install, bootstrap, upgrade, rollback, and customer-facing operating motions.

### 2.3 Key honesty constraint

Green tests are necessary but not sufficient. Launch means:

- the capabilities exist
- the failure modes are visible
- the invariants are enforced
- the operator can tell when the system is degraded
- the system can recover without human folklore

The executable launch-surface authority is
`docs/08_09_launch_surface_manifest.json`: one machine-readable artifact that
states what is included in launch, what remains target-only, which fallback
mode applies to each incomplete-but-launch-safe capability, which proof
artifact backs each launch gate, and the current capability plus endpoint
readiness matrices for the actual launch surface.

## 3. Ruthless Critical Review

## 3.1 Strategic assumptions that can fail

- Assumption: the current architecture composes cleanly.
  Risk: many layers are individually good but still not joined by one authoritative control loop.
  Consequence: local correctness, global incoherence.

- Assumption: more signals automatically improve decisions.
  Risk: signal accretion without calibration creates noise, contradictory heuristics, and false confidence.
  Consequence: expensive complexity with no reliability gain.

- Assumption: Postgres remains an acceptable substrate long enough.
  Risk: schema and query patterns may become too store-specific before the versioned-truth boundary is hardened.
  Consequence: migration cost grows silently.

- Assumption: docs describe the real system.
  Risk: the repo now contains multiple planning surfaces with different dates and maturity levels.
  Consequence: engineers implement against stale authority.

- Assumption: launch blockers will present as obvious missing features.
  Risk: the real blockers are often invisible operational gaps: stale data, unobserved failures, queue poison, tenant leakage, missing replay proofs.
  Consequence: apparent completeness masking launch fragility.

## 3.2 Major plan flaws that had to be corrected

- The old plan over-weighted architecture and under-weighted proof.
  Fix: every major layer now has a proof surface, not just an implementation target.

- The old plan allowed future-state language to blur built vs target.
  Fix: every workstream below is explicitly classified.

- The old plan bundled irreversible and reversible work together.
  Fix: capture-now and version-now data paths are treated as highest urgency.

- The old plan let dependencies hide inside "later" work.
  Fix: every blocked item now names its unlock artifact.

- The old plan invited platform creep.
  Fix: every external system must justify itself against the "can Postgres + current runtime do 80-90% of this?" test before adoption.

## 3.3 Single points of failure

- One effective truth store for current harvester state.
  Risk: if truth/derived boundaries drift, rebuild claims become fiction.
  Required mitigation: rebuild-identity tests, store boundary hardening, explicit truth-vs-derived contracts.

- One effective policy/constraint authority.
  Risk: static policy, learned constraints, and future verifier outputs can diverge.
  Required mitigation: single merge path, conflict precedence, source tagging, auditability.

- One effective launch authority doc.
  Risk: parallel docs cause contradictory execution.
  Required mitigation: this file is authoritative for launch sequencing; implementation tracking remains current-state truth only.

- One effective operator trust channel.
  Risk: if health, freshness, or queue state is only inferable from logs, support fails.
  Required mitigation: explicit status surfaces with stale/live/degraded semantics.

## 3.4 Hidden dependencies

- Auth closure depends on Keycloak or equivalent eventually, but launch progress must not wait for it.
  Action: build local seams, adapter boundaries, and tests now; keep external IdP wiring replaceable.

- Full verifier loop depends on a stable hypothesis/evidence contract.
  Action: keep ranking and learning deterministic first; verifier consumes existing primitives, not bespoke side channels.

- Harvester operational confidence depends on replayability, not just ingestion success.
  Action: status and freshness work must include replay and rebuild surfaces.

- Production observability depends on a usable backend, but core instrumentation can be built without final vendor commitment.
  Action: emit stable telemetry contracts now; backend choice remains an adapter decision.

- Launch UX depends on docs, defaults, and operator ergonomics as much as code.
  Action: install/bootstrap/repair flows are first-class launch work, not polish.

## 4. Simplification Without Scope Reduction

This plan does not cut features. It simplifies by collapsing duplicate mechanisms and enforcing stricter boundaries.

### 4.1 Simplifications we should keep

- One evidence contract for retrieval, learning, verifier, and audit.
  Do not invent separate payload shapes per subsystem.

- One constraint merge path for static policy, learned constraints, and future verifier outputs.
  Do not allow multiple independent hard-constraint injection paths.

- One harvester truth boundary.
  Raw truth tables are sacred; derived tables are rebuildable projections.

- One launch authority plan.
  This document governs launch sequencing; `implementation_tracking.md` reports actual repo state.

- One deterministic ranking path before any adaptive tuning.
  Do not smuggle LLM judging or online learning into launch-critical flows.

### 4.2 Simplifications we must still make

- Extract large orchestration methods behind narrow phase interfaces wherever behavior is now stable.
- Stop letting repository classes absorb orchestration logic that belongs in services.
- Consolidate duplicated queue/review/ack semantics across MCP tools and repositories.
- Centralize status vocabulary: `live`, `stale`, `degraded`, `replaying`, `blocked`, `unknown`.
- Normalize launch gates into a consistent shape:
  - capability
  - evidence
  - failure mode
  - operator action
  - rollback path

## 5. Layered Launch Plan

The product will launch only when all layers below reach launch-ready status or have an approved fallback that preserves the customer promise.

## 5.1 Layer 0: Execution Authority and Control Plane
Status: in progress

Goal:
- keep one authoritative launch plan
- keep current-state truth separate from target-state planning

Must be true for launch:
- every pending major feature maps to a named layer below
- every blocked item names its unlock artifact
- no doc claims shipped behavior not proven in code or tests

Risks:
- plan drift
- duplicated roadmap truth
- stale launch criteria

Implementation actions:
- maintain this plan as authority
- keep `docs/implementation_tracking.md` as implementation truth
- keep `docs/known_limitations.md` as operator-facing debt register

## 5.2 Layer 1: Core Brief Compilation
Status: partially implemented

Goal:
- produce compact, grounded, deterministic, auditable briefs

Already implemented:
- retrieval, structural retrieval, reranking, compression, governor, evidence/hypothesis primitives

Launch gaps:
- end-to-end proof that the brief contract remains stable under real task diversity
- clearer operator surfacing for why a brief contained or omitted key context
- full integration of all anti-regression and evidence surfaces into one launch-grade contract

Failure modes:
- false confidence from high-ranked but contradictory evidence
- silent omission of critical files or constraints
- compression reducing truth content without easy recovery

Required proofs:
- deterministic rendering tests
- evidence traceability from brief output back to source artifacts
- no lossy projection entering audit/gate paths

## 5.3 Layer 2: Anti-Regression and Learning Loop
Status: partially implemented

Goal:
- prevent repeated mistakes across briefs, reviews, and verified outcomes

Already implemented:
- outcomes, accepted hypothesis join, accepted-memory reinforcement, accepted-only retire enqueue, accepted-outcome provenance enforcement for resolved constraints, pending-only retire review, fail-closed retire review on non-ready suggestions, verifier-backed retire-readiness surfacing, pending-only readiness breakdowns and actionability counts for queue triage, deterministic triage recommendations from queue state, candidate-promotion readiness surfacing, fail-closed blocking of candidate promotion on explicit contrary verifier evidence

Launch gaps:
- no closed verifier-driven loop
- no automatic safe retirement policy backed by proof
- no end-to-end operational story for review queues under load or disagreement

Failure modes:
- wrong memory reinforcement
- constraint accumulation without pruning
- stale known-bad patterns persisting forever
- reviewer decisions not reflected back into system behavior consistently

Required proofs:
- hypothesis-specific reinforcement remains correct under multiple hypotheses per brief
- retire queues cannot be replayed or status-flipped incorrectly
- manual review flow is idempotent, auditable, and supportable
- degraded verifier availability does not corrupt state

## 5.4 Layer 3: Harvester Truth, Signals, and Replay
Status: partially implemented

Goal:
- maintain trustworthy historical code intelligence from raw truth through rebuildable projections

Already implemented:
- raw commit ingestion
- co-change and entropy signals
- defect corpus/history
- fragility and yield foundations
- rebuild/replay substrate

Launch gaps:
- no operator-grade freshness/liveness surface
- no completed proof that rebuilds and replays are visible, recoverable, and safe in degraded states
- store boundary still needs explicit hardening against future lock-in

Failure modes:
- stale ingest mistaken for live truth
- derived tables drifting from raw truth
- generated-code contamination poisoning co-change signals
- replay success claimed without proof

Required proofs:
- rebuild identity over truth-derived boundaries
- generated-ness is a query-time property, not data loss at ingest
- freshness semantics are surfaced to operators, not inferred from logs
- dirty-session and retry behavior are stable

## 5.5 Layer 4: Verifier and Assay
Status: planned

Goal:
- provide execution-grounded validation of hypotheses, edits, and regression prevention claims

Why this is launch-critical:
- without execution-grounded verification, CHIPS remains a strong advisor but not a reliable correctness system

Launch gaps:
- no complete verifier loop
- assay exists only as read-only signal foundations, not a full launch-grade decision support layer

Failure modes:
- plausible but wrong hypotheses surviving ranking
- false mastery/usefulness metrics due to weak reward definitions
- verifier becoming a black box or silently skipped step

Required proofs:
- deterministic verifier contract where possible
- explicit degraded behavior when verifier inputs are missing
- no reward or score derived from unverifiable or compressed artifacts

## 5.6 Layer 5: Auth, Tenancy, and Security Boundaries
Status: in progress

Goal:
- every request, persistence path, and sensitive action is tenant-safe and auth-safe

Launch gaps:
- full closure across every entrypoint remains unfinished
- external IdP dependency may be unavailable on schedule

Failure modes:
- tenant leakage
- ambiguous authority for actions
- local/dev auth assumptions leaking into launch behavior

Execution rule:
- do not wait for final external auth integration to harden internal seams
- continue implementing adapter boundaries, explicit authority plumbing, and proof tests now

Required proofs:
- tenant-leading keys and filters everywhere they must exist
- authority recorded for state-changing outcomes and reviews
- degraded auth mode is explicit and limited, never accidental

## 5.7 Layer 6: MCP Tools and Operator Surfaces
Status: in progress

Goal:
- expose safe, supportable, observable tools to agents and operators

Launch gaps:
- incomplete operator-facing surfacing for queue state, harvester freshness, and degradation modes
- possible duplication or inconsistent semantics across tool modules

Failure modes:
- tools appear successful while backend state is stale or partial
- queue/review semantics differ by endpoint
- operators need direct DB inspection to understand state

Required proofs:
- contract tests on every state-changing MCP tool
- explicit error/status semantics
- launch-grade health and status tools for operational trust

## 5.8 Layer 7: Observability, Metrics, and Decision Logging
Status: partially implemented

Goal:
- make system decisions explainable, traceable, and supportable

Already implemented:
- decision log substrate
- spans
- normalization and bodyless evidence
- decomposed build phases

Launch gaps:
- incomplete end-to-end consumption story for emitted telemetry
- repo metrics and some dashboards remain blocked by missing consumer surfaces

Failure modes:
- instrumentation exists but no one can use it
- metrics drift from source truth
- operator confidence depends on private knowledge

Required proofs:
- emitted telemetry ties back to real user-visible actions
- metrics have one authority path
- absent backend consumers do not block code-level observability progress

## 5.9 Layer 8: Runtime Operations and Recovery
Status: planned

Goal:
- launch with installation, bootstrap, repair, replay, rollback, and upgrade motions that are tested

Launch gaps:
- likely undocumented or untested unhappy paths
- environment instability risks hiding real operational defects

Failure modes:
- support requires repo archaeology
- upgrade leaves schema/runtime mismatch
- partial failure has no safe restart path

Required proofs:
- bootstrap from clean environment
- restart after partial failure
- replay/rebuild after corruption or stale state
- rollback path for schema and runtime changes

## 5.10 Layer 9: Launch Packaging and Customer Readiness
Status: planned

Goal:
- package CHIPS as a real product, not just a working codebase

Launch gaps:
- customer installation path
- support runbooks
- release checklist
- launch defaults and safety flags

Failure modes:
- internally operable but externally unlaunchable
- hidden manual steps
- no stable release artifact story

Required proofs:
- reproducible install
- upgrade notes
- operator documentation aligned to real code
- release readiness checklist with named owners

## 6. Critical Decisions and Tradeoffs

## 6.1 Postgres now, Dolt later by trigger

Decision:
- keep current harvester vertical on Postgres while hardening the store boundary

Pros:
- preserves current delivery velocity
- avoids premature migration
- keeps replay and rebuild work useful regardless of future store choice

Cons:
- lock-in risk grows if boundaries are not hardened immediately
- future migration still carries cost

Required discipline:
- do not build pseudo-versioning into Postgres adapters
- record every place that truly wants versioned truth semantics

## 6.2 Deterministic-first learning before adaptive tuning

Decision:
- launch on deterministic ranking/learning rules before contextual bandits or RL-style tuning

Pros:
- auditable
- testable
- easier to support

Cons:
- potentially slower optimization
- lower early adaptation

Required discipline:
- do not let non-deterministic judging contaminate launch-critical reward paths

## 6.3 Full scope, phased proof

Decision:
- keep all planned capabilities in scope, but activate them only when their prerequisites are proven

Pros:
- preserves ambition
- reduces fake progress

Cons:
- requires constant honesty in docs
- can feel slower than broad partial implementations

## 7. Blockers, Sidesteps, and Continue-Anyway Rules

If a dependency is unavailable, do not stop the program unless the missing piece is itself the artifact being implemented.

### 7.1 If external auth is unavailable

- build internal auth boundaries, authority plumbing, and test seams
- document external integration as blocked
- continue with all non-IdP-dependent code

### 7.2 If dashboard/metrics backend is unavailable

- keep telemetry emission, schemas, and contract tests moving
- document backend-consumer gap
- continue with code and local proofs

### 7.3 If verifier inputs are partially unavailable

- build deterministic scaffolding, degraded-status semantics, and storage contracts
- never synthesize fake verification success

### 7.4 If the environment is flaky

- treat harness instability as a first-class defect
- reduce reliance on exploratory shell workflows
- keep progressing through narrow code/doc slices that can be proven locally

## 8. Launch Gates

Launch is blocked until every gate below is green or has an explicit approved fallback preserving the customer promise.

- Gate A: core brief determinism and traceability
- Gate B: anti-regression loop does not reinforce or retire incorrectly
- Gate C: harvester truth/replay/freshness is operator-visible and recoverable
- Gate D: verifier/assay path is real enough to justify reliability claims
- Gate E: tenancy/auth boundaries are proven across state-changing paths
- Gate F: MCP/operator surfaces expose degraded/live/stale state clearly
- Gate G: telemetry and decision logs are usable, not decorative
- Gate H: runtime bootstrap/repair/rollback is documented and tested
- Gate I: packaging/support/release process is executable by someone other than the implementer

## 9. Recommended Near-Term Execution Order

This is the fastest path that preserves architecture and full scope.

1. Finish launch-authority hygiene.
   Keep this file, implementation tracking, and known limitations synchronized.

2. Close the smallest remaining T1/T2 seams with proof.
   Focus on harvester liveness/freshness/status, replay visibility, and remaining anti-regression control points.

3. Build verifier scaffolding and assay surfaces on top of existing evidence/hypothesis and signal contracts.

4. Close auth and operator-surface gaps in parallel.
   These are launch blockers even when the underlying algorithms are strong.

5. Finish runtime operations and packaging.
   Do not leave bootstrap/repair/rollback until the end; prove them while the system is still malleable.

## 10. What Must Not Happen

- Do not present planned capabilities as shipped.
- Do not add new stores or services without proving current substrate insufficiency.
- Do not let compressed or inferred artifacts become audit truth.
- Do not deepen Postgres coupling in ways that preclude later truth-store migration.
- Do not build gate behavior before gate inputs and contracts are explicit.
- Do not let operator trust depend on reading logs or source code.

## 11. Definition of Launch Readiness

CHIPS is launch-ready when:

- the full product promise is implemented or guarded by explicit fallback
- every launch-critical layer has proof, not just code
- operators can detect stale, degraded, replaying, blocked, and healthy states directly
- anti-regression claims are backed by verifier-aware evidence, not intuition
- tenant and authority boundaries are proven
- installation, upgrade, repair, and rollback are executable from docs
- a customer or operator can succeed without the original implementer in the loop

## 12. Immediate Next Work

Priority now:

- continue hardening the launch-critical seams that convert strong components into a trustworthy whole
- prefer narrow, proof-heavy slices
- update this plan whenever a former assumption becomes code or a new hidden dependency is discovered

This plan keeps all layers in scope. Simplification is allowed only when it removes accidental complexity, duplicated mechanisms, or speculative infrastructure. Scope reduction is not authorized.
