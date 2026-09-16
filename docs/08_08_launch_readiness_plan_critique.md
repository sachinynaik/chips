# Ruthless Critical Review: Launch Readiness Completion Plan

**Date:** 2026-08-08
**Target under review:** [08_08_launch_readiness_completion_plan.md](C:\sachinynaik\chips\docs\08_08_launch_readiness_completion_plan.md)
**Review stance:** adversarial, implementation-facing, scope-preserving
**Authority references:** [A0-architecture-reconciliation.md](C:\sachinynaik\chips\docs\adr\A0-architecture-reconciliation.md), [implementation_tracking.md](C:\sachinynaik\chips\docs\implementation_tracking.md), [known_limitations.md](C:\sachinynaik\chips\docs\known_limitations.md), [02_06_execution_ledger.md](C:\sachinynaik\chips\docs\02_06_execution_ledger.md), [chips-execution-decision-sheet.md](C:\sachinynaik\chips\docs\design_docs\18_06\chips-execution-decision-sheet.md)

---

## 1. Bottom-line verdict

The plan is directionally correct, but it is **not yet a production execution plan** in the strict sense. It is still partly a **strategy document** masquerading as a delivery plan. Its biggest failure is not missing ideas; it is missing **operational sharpness**:

- too many outcomes are described without an owning subsystem or artifact
- multiple layers still depend on the same unproven pieces without a dependency ledger at the task level
- several “sidestep and continue” rules are correct in principle but **dangerous unless translated into enforceable engineering patterns**
- some launch gates are phrased as truths to achieve, not as binary checks with direct evidence

The good news: it can be simplified substantially **without cutting scope**. The simplification is architectural and operational:

- separate **launch execution** from **target-architecture stewardship**
- collapse repeated “sidestep” ideas into a small set of standard fallback patterns
- move from layer prose to a **capability matrix with owners, dependencies, proofs, and fallback mode**

That simplification preserves all layers and all intended outcomes while making the plan executable.

---

## 2. Major assumptions the plan is making

These assumptions are load-bearing. Several are unstated or under-specified.

### A. “Launch-ready” can exclude large target-only areas without stakeholder confusion

This is probably true internally, but only if every consumer of the plan accepts A0’s lineage split. If any stakeholder interprets “100% launch readiness” as “all declared architecture is shippable,” the plan fails politically even if it succeeds technically.

**Risk:** terminology mismatch becomes a release blocker late.
**Fix:** define “launch surface” as an explicit bounded artifact, not just a principle.

### B. The built lineage can deliver enough safety without the gate

This is plausible, but the plan does not name a **substitute safety stack** as a first-class launch construct. It mentions constraints, shadow verifier, auditability, and manual review, but does not package them as a coherent launch-control plane.

**Risk:** safety remains scattered across features and never becomes operationally legible.
**Fix:** create a named “pre-gate launch safety bundle” composed of exact built components and required proofs.

### C. The harvester daemon can become operationally reliable fast enough

This is the largest hidden dependency in the whole plan. Multiple layers assume fresh signals:

- L2 needs live signal accumulation
- L3 wants harvester freshness dashboards
- L4 wants verifier-aware anti-regression context
- future L5 prerequisites assume stable signal baselines

If the harvester is not continuously running in a trustworthy environment, large parts of the launch narrative degrade from “evidence-driven” to “periodic demo-grade.”

**Risk:** the daemon is the real launch SPOF and the plan understates it.
**Fix:** elevate harvester operationalization from “one item in L2” to a cross-layer critical dependency.

### D. External systems can always be replaced by safe local substitutes

This is only partly true. Auth, telemetry backends, and target stores can usually be abstracted. But some missing systems change more than plumbing:

- auth provider absence changes claims, refresh, revocation, and trust boundaries
- missing telemetry backend changes on-call usability, not just emission correctness
- absent production traffic changes whether dashboards and alerting are meaningful

**Risk:** the plan conflates “contract-testable” with “production-behavior equivalent.”
**Fix:** classify sidesteps into “functionally equivalent for launch” vs “engineering-progress-only substitute.”

### E. Manual confirmation is sufficient to keep L4 safe while still being useful

This is true for safety, but not necessarily for throughput. The plan assumes manual promotion/retirement will scale without proving operator workflow cost.

**Risk:** L4 ships as an insight queue, not as a practical anti-regression control.
**Fix:** define an operator workflow budget and decision latency target for constraint review.

---

## 3. Gaps and mistakes in the plan

## 3.1 The plan is layer-complete but not capability-complete

The plan covers all `L0-L9`, but several required launch capabilities cut across layers and are not represented as first-class end-to-end flows:

- **launch safety flow**: brief -> constraint injection -> operator review -> verifier shadow -> post-outcome write-back
- **signal freshness flow**: repo changes -> harvester -> derived signals -> dashboards -> operator use
- **tenant-safety flow**: request entrypoint -> tenant resolution -> retrieval filters -> persistence -> metrics grouping
- **recovery flow**: failure -> telemetry -> diagnosis -> replay/rebuild -> restored service

Without these cross-layer flows, teams can check off layer tasks while still missing the actual launch-critical paths.

## 3.2 “Contract tests” are overused as a generic success phrase

The plan repeatedly says “contract-tested,” but does not separate:

- API contract tests
- schema contract tests
- behavior contract tests
- failure-path contract tests
- replay invariance tests
- operator workflow acceptance tests

That matters because a system can pass API contract tests and still be non-launchable operationally.

## 3.3 The anti-regression tranche is under-specified

The plan correctly identifies L4 as a major gap, but the actual missing design decisions are not fully called out:

- where accepted-hypothesis identity is stored
- how accepted-hypothesis identity relates to `brief_outcomes`
- whether retire suggestions live in the same queue or a separate queue
- whether a retire suggestion is generated at feedback time or verifier-label time
- how replayability works when outcomes arrive before verifier labels mature

This is the single most important near-term code path and the plan still leaves too much ambiguity in it.

## 3.4 The plan understates the operational cost of launch dashboards

“Provision minimal Grafana dashboards” sounds small but actually implies:

- telemetry completeness
- metric naming stability
- dashboard ownership
- alert policy
- freshness thresholds
- service discovery / exporter deployment

The plan names the dashboard but not the operating model.

## 3.5 The plan does not explicitly constrain accidental launch-surface sprawl

It correctly freezes blocked layers in prose, but it does not define a practical enforcement mechanism such as:

- launch manifest
- allowed feature list
- feature flag map
- endpoint readiness matrix

Without that, it is easy for half-built features to drift into the launch surface unintentionally.

## 3.6 L8 is too passive

“Keep boundaries clean” is correct, but too vague for a launch plan. It needs explicit engineering checks:

- no business logic in storage adapters
- no metrics defined inside dashboards
- no target-store vocabulary leaked into runtime claims
- all derived-state tables rebuildable from truth

Without those, “boundary hygiene” becomes aspiration.

---

## 4. Hidden dependencies

These dependencies are present even though the plan does not always name them.

### A. Harvester daemon -> almost everything evidence-shaped

This is the largest hidden dependency and likely the real launch bottleneck.

### B. Tenant enforcement -> every launch metric

If tenant boundaries are soft or duplicated inconsistently, dashboards, verifier outcomes, and memory retrieval all become unsafe. This is not just L1 retrieval debt; it is a cross-layer correctness dependency.

### C. Replayability -> L2, L4, L5, and future launch incident recovery

Replay is treated partly as a signal concern, but it is actually a system integrity concern. If replay is weak:

- harvester recovery is weak
- anti-regression write-back is less auditable
- later learning metrics are irreproducible

### D. Decision-log shape -> every future “frozen for launch” layer

Even if L5 remains blocked, the plan depends on the current decision-log shape being sufficient for later activation. If that schema is wrong or too thin, launch “freezes” technical debt into future lock-in.

### E. Cross-OS verification -> L6 promotion decision

The plan treats this as one gate among many, but it is a hard dependency on whether compact context can safely be a launch path. No non-Linux runner means no genuine proof.

### F. Operator workflow maturity -> L4 usefulness

Constraint review, retire suggestions, and verifier-linked evidence are only useful if the operator can actually navigate and act on them. That is a workflow dependency, not just a data dependency.

---

## 5. Failure modes and single points of failure

## 5.1 Harvester daemon as SPOF

If it stops, signal freshness silently degrades and the rest of the product keeps looking healthy for too long. That is worse than a hard failure.

**Mitigation needed:** freshness SLO, dead-man alert, replay procedure, explicit stale-data indicator in operator surfaces.

## 5.2 Decision-log schema as a long-lived design SPOF

A thin or wrong decision-log schema will not fail immediately. It will quietly make L4/L5/L3 less reproducible and less queryable later.

**Mitigation needed:** schema review against every downstream consumer, not just current code.

## 5.3 Manual-review anti-regression as a throughput SPOF

If one operator is required for every meaningful L4 action, the queue can become a human bottleneck and anti-regression will decay into backlog theater.

**Mitigation needed:** queue aging metrics, operator latency thresholds, explicit escalation/triage rules.

## 5.4 Grafana as observability SPOF by perception

Even if spans/metrics are correct, operators will judge the system by dashboards. If dashboards are stale or misleading, incident response quality collapses despite correct backend telemetry.

**Mitigation needed:** dashboard ownership, versioning, contract checks, and runbooks.

## 5.5 Local substitutes becoming permanent hidden production paths

The “sidestep” rule is powerful but dangerous: temporary adapters can become permanent shadow architecture with no explicit graduation decision.

**Mitigation needed:** every sidestep must declare:

- intended permanence class
- graduation trigger
- removal trigger

## 5.6 Multi-tenant retrieval logic duplication as latent security SPOF

Known limitation L2 is not cosmetic. Repeated tenant clause logic is the kind of defect that reopens launch-blocking data leakage via one missed edit.

**Mitigation needed:** centralize tenant scoping before launch if possible, or enforce with exhaustive tests if not.

---

## 6. Unknowns the plan does not resolve

- What exactly is the **launch repo** and is the plan for one repo or one tenant or one deployment?
- What is the **operator persona** for L4/L3? Engineer? SRE? product owner?
- What is the launch **traffic shape**? internal-only, shadow, or customer-facing?
- What are the actual **latency SLOs** for brief compilation and harvester freshness?
- Is auth launch scope real, or is “Keycloak” an illustrative placeholder?
- Are launch dashboards required for release, or merely for post-launch operations?
- Is compact context intended to be default-on at launch if proven, or strictly optional?
- What is the launch rollback model if the verifier or harvester begins producing bad data?

These are not necessarily blockers to coding, but they are blockers to honest launch signoff.

---

## 7. Critical decisions the plan makes, with pros and cons

## Decision 1: Treat target-only layers as non-launch-critical unless explicitly pulled in

**Pros**
- respects A0
- avoids impossible scope explosion
- preserves the target architecture without fake shipping

**Cons**
- easy for readers to misread as “those layers don’t matter”
- requires strong truth discipline everywhere else

## Decision 2: Sidestep unavailable dependencies with adapters/stubs/shadow paths

**Pros**
- keeps engineering moving
- improves testability and modularity
- avoids hostage-taking by infra or external services

**Cons**
- creates risk of substitute paths fossilizing
- can blur functional equivalence vs engineering-only progress

## Decision 3: Keep L5 blocked for launch

**Pros**
- correct per ledger
- avoids fake adaptivity
- simplifies operations and debugging

**Cons**
- some stakeholders may expect “intelligence” that is not live yet
- requires clear messaging so deterministic launch is seen as deliberate, not missing

## Decision 4: Use manual confirmation to keep L4 safe

**Pros**
- strong safety boundary
- respects locked contract
- avoids unsupervised constraint pollution

**Cons**
- creates operator bottleneck risk
- may reduce anti-regression loop effectiveness if UX/workflow is weak

## Decision 5: Keep Postgres/pgvector as launch substrate

**Pros**
- realistic
- avoids migration risk pre-launch
- maintains implementation momentum

**Cons**
- requires active discipline to prevent deeper lock-in
- can make target-memory architecture feel indefinitely deferred

---

## 8. Modularity, efficiency, and maintainability audit

This section audits the **implied code shape** the plan would produce if followed well or badly.

## 8.1 Where the plan points toward good modularity

- auth via provider adapter + local issuer seam
- target stores behind clean storage boundaries
- verifier-backed anti-regression as explicit data flow rather than hidden side effects
- telemetry emitted in CHIPS, surfaced elsewhere
- replay as a first-class invariant

These are all strong modularity signals.

## 8.2 Where the plan risks poor modularity

### A. Layer-based implementation may create cross-cutting tangles

The plan is written by layer, but many code changes are flow-based. If implemented literally layer-by-layer, the team may repeatedly touch the same runtime surfaces in separate passes, increasing coupling and regressions.

**Better pattern:** execute by **cross-layer capability slice** for built surfaces:

- anti-regression flow
- harvester freshness/replay flow
- on-call observability flow
- compact-context decision flow

This preserves scope and reduces code churn.

### B. “Operator surface” is underspecified and can become ad hoc

If operator actions are added incrementally without a coherent review model, MCP tools and queues can become inconsistent. That hurts maintainability.

**Better pattern:** define an operator-review aggregate with stable verbs and artifacts:

- inspect
- acknowledge
- promote
- suggest retire
- confirm retire

### C. Replay can become duplicated logic

If each subsystem invents its own replay behavior, maintainability collapses.

**Better pattern:** one shared replay/rebuild contract with subsystem-specific adapters.

### D. Fallback modes can sprawl

“shadow/manual/local stub/internal only” are useful, but if each subsystem invents its own vocabulary and mechanics, the codebase becomes inconsistent.

**Better pattern:** standard fallback mode enum or policy vocabulary across features.

## 8.3 Efficiency and performance concerns

### A. Harvester replay proofs can become expensive if naively run full-table

Need incremental verification, bounded replay checks, and selective rebuild tests; otherwise launch validation becomes too slow.

### B. Verifier-backed write-back risks synchronous coupling

If feedback submission, verifier labeling, and queue suggestion logic become one synchronous path, runtime latency and failure coupling will worsen.

**Better pattern:** durable write, then async/post-write derivation where possible.

### C. Dashboard queries can become the hidden performance tax

Even with `repo_metrics_v`, expensive joins or freshness calculations can make dashboards a production cost center.

**Better pattern:** precompute only where necessary; keep authoritative semantics centralized but execution paths bounded.

### D. Operator review joins may grow without indexes/shape review

Queue + verifier outcome + brief context + lineage views can become expensive quickly.

**Better pattern:** explicit read model optimized for operator review, not repeated ad hoc joins.

## 8.4 Testability concerns

The plan strongly values tests, but it does not classify them. For production readiness, it needs:

- contract tests
- replay invariance tests
- failure-path tests
- shadow-mode tests
- operator-flow acceptance tests
- migration/schema tests
- telemetry contract tests

Without that taxonomy, “tested” will remain ambiguous.

---

## 9. How to simplify the plan without cutting scope

This is the most important improvement section.

## Simplification 1: Reframe from “10 layers” to “4 launch programs”

Keep all layers in scope, but execute through four programs:

1. **Launch Truth Program**
   - L0, launch-surface declaration, docs truth, blocked-layer boundaries
2. **Runtime Safety Program**
   - L1 + L4 + L7 substitute safety bundle
3. **Signal Integrity Program**
   - L2 + replay + daemon + L8 boundary hygiene
4. **Operational Trust Program**
   - L3 + L6 launch decision + L9 dependency hygiene + L5 freeze discipline

This does not cut a single feature. It merely replaces layer-by-layer implementation with maintainable delivery streams.

## Simplification 2: Standardize all sidesteps into one fallback framework

Instead of each layer inventing its own workaround, define four standard launch fallback modes:

- `stubbed`
- `shadow`
- `manual`
- `deferred_non_launch`

Each capability must declare exactly one fallback mode if its ideal form is unavailable.

This preserves scope while making the code and docs much easier to maintain.

## Simplification 3: Create one launch-surface manifest

The plan currently spreads launch truth across multiple docs. Add one manifest that says:

- included features
- excluded target-only features
- fallback mode for each incomplete but launch-safe capability
- proof artifact for each launch gate

This does not reduce scope. It makes scope executable.

## Simplification 4: Move from prose “exit evidence” to a readiness matrix

For each capability, define:

- owner
- implementation artifact
- dependency
- fallback mode
- test proof
- operator proof
- launch status

That is the maintainable way to execute this plan.

## Simplification 5: Define one pre-gate launch safety bundle

Bundle all L7 substitutes into one named launch construct:

- deterministic constraints
- shadow verifier
- operator review queue
- audit trail
- explicit non-existence of DRC/Signoff

This preserves all intended safety outcomes without pretending the gate exists.

## Simplification 6: Make “harvester operationalization” a top-level program, not an L2 bullet

This is a simplification because it reflects reality: the daemon is a cross-layer dependency, not merely one work item in L2.

---

## 10. What the corrected plan should add

The original plan should be strengthened with these additions:

1. **Launch surface declaration**
2. **Capability readiness matrix**
3. **Fallback-mode standard**
4. **Named pre-gate launch safety bundle**
5. **Harvester operationalization as a top-level critical dependency**
6. **Operator workflow budget for L4**
7. **Test taxonomy**
8. **Rollback and stale-data response model**

None of these cut scope. They make the same scope executable.

---

## 11. Final adversarial verdict

The plan is **worth keeping**, but it is **not yet strict enough to drive a high-confidence launch without interpretation drift**.

Its biggest strengths:

- correct built-vs-target framing
- good refusal to stall on unavailable systems
- correct freezing of blocked learning/gate ambitions
- strong emphasis on runtime truthfulness

Its biggest flaws:

- not operationally sharp enough
- under-specifies the anti-regression closure path
- hides the harvester daemon as a layer concern instead of the launch-critical dependency it is
- does not yet turn launch readiness into a single executable manifest

### Final recommendation

Keep the plan’s scope exactly as-is, but refactor it into:

1. a **launch-surface manifest**
2. a **capability readiness matrix**
3. four **execution programs**
4. one **fallback-mode standard**

That is the simplest way to preserve all features, all layers, and all desired outcomes while making the implementation modular, efficient, performant, testable, and maintainable.
