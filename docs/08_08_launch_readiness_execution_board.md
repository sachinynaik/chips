# CHIPS Launch Readiness Execution Board

**Date:** 2026-08-08
**Status:** execution board derived from the launch plan
**Source plan:** [08_08_launch_readiness_completion_plan.md](C:\sachinynaik\chips\docs\08_08_launch_readiness_completion_plan.md)
**Purpose:** turn the launch-readiness plan into an implementation board with tranche order, acceptance proof, stop conditions, and non-goals.

---

## 1. How to use this board

This board is the execution-facing companion to the launch-readiness plan.

Use it for:

- tranche ordering
- acceptance proof
- blocker handling
- launch-surface discipline

Do **not** use it to redefine scope. It preserves the full `L0-L9` plan and converts it into tractable delivery slices.

---

## 2. Global execution rules

These apply to every tranche.

### 2.1 Hard rules

- Do not activate blocked ledger capabilities early.
- Do not build `L7` gate code before Track 2 P0 exists.
- Do not deepen storage lock-in unnecessarily.
- Do not let target-only features drift into the launch surface.
- Every blocker gets a fallback mode: `stubbed`, `shadow`, `manual`, or `deferred_non_launch`.

### 2.2 Proof rule

No tranche is complete without:

1. code artifact
2. tests or operational proof
3. truth-doc update if layer status or debt changed

### 2.3 Stop rule

Stop a tranche and re-scope only when:

- the dependency is truly external and cannot be stubbed/shadowed/manualized safely
- the required proof cannot be produced from current repo/runtime state
- the work would violate the execution ledger or A0

---

## 3. Launch programs

These are the governing execution streams.

| Program | Goal | Covers |
|---|---|---|
| A. Launch Truth | keep launch claims accurate and bounded | `L0`, launch manifest, frozen/target-only boundaries |
| B. Runtime Safety | make runtime and anti-regression safe enough to launch | `L1`, `L4`, pre-gate launch safety bundle |
| C. Signal Integrity | make signals live, replayable, and trustworthy | `L2`, `L8` boundary hygiene |
| D. Operational Trust | make ops/debugging/feature posture launch-safe | `L3`, `L5`, `L6`, `L9` |

---

## 4. Tranche map

This is the recommended delivery sequence.

| Tranche | Program | Primary layers | Goal |
|---|---|---|---|
| T0 | A | L0 | freeze launch surface and truth docs |
| T1 | B | L1 + L4 | finish verifier-linked anti-regression write-back semantics |
| T2 | C | L2 | make harvester live and replay-safe for the launch repo |
| T3 | D | L3 | prove launch telemetry and minimal dashboards |
| T4 | D | L6 | make a binary compact-context launch decision |
| T5 | A + D | L5 + L7 + L8 + L9 | enforce frozen/target-only boundaries and launch dependency hygiene |

This is the shortest credible path to launch readiness.

---

## 5. Tranche details

## T0 — Launch Truth Freeze

**Program:** A
**Layers:** L0
**Purpose:** make the launch surface explicit before more code lands.

### Deliverables

- executable launch-surface manifest at `docs/08_09_launch_surface_manifest.json`
- capability readiness matrix and endpoint readiness matrix embedded in that manifest
- truth docs point to the same launch interpretation
- blocked and target-only features are marked as non-launch

### Acceptance proof

- [08_09_launch_surface_manifest.json](C:\sachinynaik\chips\docs\08_09_launch_surface_manifest.json) exists and is machine-readable
- [08_08_launch_readiness_completion_plan.md](C:\sachinynaik\chips\docs\08_08_launch_readiness_completion_plan.md) reflects current launch classes
- [implementation_tracking.md](C:\sachinynaik\chips\docs\implementation_tracking.md) does not contradict launch posture
- [known_limitations.md](C:\sachinynaik\chips\docs\known_limitations.md) includes any currently accepted launch debt

### Stop conditions

- if launch-surface claims depend on unverified runtime behavior, pause and get the runtime evidence first

### Non-goals

- no code changes solely to satisfy documentation aesthetics

---

## T1 — Anti-Regression Loop Closure

**Program:** B
**Layers:** L1, L4
**Purpose:** make anti-regression operationally useful without violating the manual-confirmation invariant.

### Deliverables

- authoritative accepted-hypothesis selection in the feedback/outcome path
- constraint-resolution/retire-suggestion semantics
- replayable, auditable write-back flow
- operator-visible retire suggestions or equivalent queue semantics
- queue aging / review latency measurement

### Acceptance proof

- end-to-end tests for:
  - rejected hypothesis -> durable review candidate
  - verified-good outcome -> retire suggestion path
  - verifier-linked evidence visible on operator path
  - audit replay of write-back artifacts
- docs updated if limitation L12 materially changes

### Stop conditions

- if accepted-hypothesis authority cannot be represented in the current feedback contract without ambiguous semantics, stop and define that contract first

### Non-goals

- no automatic active-constraint creation
- no activation of blocked learning math

---

## T2 — Harvester Operationalization and Replay

**Program:** C
**Layers:** L2
**Purpose:** turn the signal substrate into a live launch dependency rather than a dormant code path.

### Deliverables

- harvester daemon/service running for the launch repo
- freshness signal and threshold
- replay/rebuild proof from raw truth
- stale-data response path
- explicit note if any baseline history is unrecoverable

### Acceptance proof

- ops/service artifact in repo or documented deploy path
- live-run evidence
- replay/rebuild test or operator proof
- truth doc update if the daemon changes limitation state

### Stop conditions

- if no stable environment exists yet, fall back to a documented shadow/manual operational mode but do not pretend the daemon is launch-real

### Non-goals

- no multi-repo expansion
- no Oxigraph/Qdrant migration work

---

## T3 — Launch Telemetry and Dashboards

**Program:** D
**Layers:** L3
**Purpose:** make the launch path operable under failure.

### Deliverables

- telemetry contract coverage for runtime/feedback/verifier/harvester paths
- minimal Grafana dashboard set
- top failure-mode runbooks
- stale-data/operator warning indicators where needed

### Acceptance proof

- telemetry contract tests green
- dashboard definitions present and tied to CHIPS-owned metrics only
- operator runbook doc(s) saved in repo

### Stop conditions

- if dashboard semantics are not trustworthy yet, stop at emitted telemetry + runbooks and keep the dashboard class non-launch

### Non-goals

- no mastery/OPE/online-learning visualization
- no custom UI unless Grafana is proven insufficient

---

## T4 — Compact Context Launch Decision

**Program:** D
**Layers:** L6
**Purpose:** explicitly decide whether compact context is in or out of the launch path.

### Deliverables

- one binary decision:
  - promoted for launch
  - not promoted for launch
- if not promoted, clean fallback to existing compiler path

### Acceptance proof

- promotion gate evidence if promoted
- config/feature-path proof if not promoted
- truth docs updated to reflect the decision

### Stop conditions

- if cross-OS or consumer-proof gate is absent, default to non-launch

### Non-goals

- no partial promotion
- no “probably safe” default-on behavior

---

## T5 — Frozen/Target-Only Boundary Enforcement

**Program:** A + D
**Layers:** L5, L7, L8, L9
**Purpose:** ensure launch does not silently depend on blocked or aspirational systems.

### Deliverables

- explicit non-launch posture for L5 reward consumers
- explicit non-claim posture for L7
- storage-boundary hygiene checks for L8
- classified dependency posture for L9 tools

### Acceptance proof

- docs and runtime surfaces do not imply active learning/gate/target-store behavior
- no launch dependency on unproven external tools
- any remaining optional tooling is clearly labeled

### Stop conditions

- if a blocked or target-only feature is found in the real launch surface, reclassify the launch surface before proceeding

### Non-goals

- no reward activation
- no DRC/signoff code
- no target-memory migration

---

## 6. Capability checklist

Use this checklist to track readiness at a finer grain than layers.

| Capability | Tranche | Required proof |
|---|---|---|
| Context brief runtime contracts | T1 | API + failure-path tests |
| Tenant enforcement | T1 | boundary tests across entrypoint and persistence paths |
| Anti-regression write-back | T1 | end-to-end tests + audit proof |
| Harvester liveness | T2 | live-run evidence + freshness proof |
| Replay/rebuild | T2 | replay invariance or documented rebuild proof |
| Telemetry coverage | T3 | contract tests |
| Launch dashboards | T3 | panel definitions + operator validation |
| Compact-context decision | T4 | explicit promote-or-fallback proof |
| Learning freeze | T5 | non-entry proof |
| Gate non-claim | T5 | doc/runtime language check |
| Target-store non-dependency | T5 | boundary proof |
| Tool dependency classification | T5 | roadmap/ADR classification alignment |

---

## 7. Readiness evidence pack

Before claiming launch readiness, assemble one evidence pack containing:

- test results for each launch-critical capability
- telemetry contract proof
- dashboard artifact list
- harvester liveness/replay proof
- anti-regression operator-flow proof
- launch-surface manifest snapshot
- known limitations snapshot

Without this pack, the launch claim is not auditable.

---

## 8. Memory and truth-doc policy

For every tranche:

- if it changes durable repo truth, write Serena memory
- if it changes accepted debt, update `known_limitations.md`
- if it changes layer state or next-slice truth, update `implementation_tracking.md`

Do not leave launch decisions only in commit history or chat.

---

## 9. Immediate execution recommendation

Start with:

1. **T1 Anti-Regression Loop Closure**
2. **T2 Harvester Operationalization and Replay**
3. **T3 Launch Telemetry and Dashboards**

Do not start T4 or T5 before those three have objective proof, because launch readiness without runtime safety, live signals, and operable telemetry is mostly theater.
