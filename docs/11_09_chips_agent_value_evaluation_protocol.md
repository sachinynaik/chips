# CHIPS Agent Value Evaluation Protocol

## 1. Motivation

CHIPS exists to make coding agents more effective by compiling concise, deterministic,
repository-grounded development briefs. The product claim is not that CHIPS can retrieve
interesting code, produce fewer tokens, or make a demo look more informed. The claim to
test is narrower and more valuable:

> Given the same new engineering task, a coding agent supplied with a CHIPS brief reaches
> independently verified correctness with less effort, less rework, or better scope control
> than an otherwise equivalent agent supplied only with the normal user prompt.

This protocol defines the first evidence-producing experiment. It is a forward-looking
development evaluation, not a historical replay and not an internal component benchmark.
Historical replays remain useful for regression and reproducibility studies, but they do
not answer whether CHIPS helps an agent build a new feature or fix a newly reported bug.

## 2. Goals and Non-Goals

### Goals

- Evaluate the core loop: high-level engineering task -> deterministic CHIPS brief ->
  coding-agent implementation -> independent verification.
- Measure correctness before efficiency.
- Test whether CHIPS helps with real repository navigation, business constraints, and
  cross-module design choices without handing the agent the answer.
- Produce durable evidence artifacts that can be reviewed, reproduced, and compared across
  future tasks.
- Identify product gaps honestly. A weak or empty brief is evidence of a missing capability,
  not a reason to inject hidden file paths or extra guidance.

### Non-Goals

- Prove general model superiority from one task.
- Use historical fixes as the primary product-value experiment.
- Judge agent reasoning from prose, self-reported confidence, or an LLM judge.
- Optimize a benchmark by leaking post-task truth, expected paths, hidden tests, or manual
  solution hints into either arm.
- Treat token reduction as success if verified correctness or scope discipline declines.

## 3. Experiment Design

### 3.1 Two Arms

Each task is executed by two fresh instances of the same coding-agent configuration.

| Arm | Input |
| --- | --- |
| Control | The normal user prompt only: the task statement a developer would enter. |
| Treatment | The identical normal user prompt plus the persisted CHIPS development brief. |

The treatment brief is compiled from the same pre-task repository state that both agents
receive. It must be derived from the high-level task alone. The coordinator must not add
accepted file paths, implementation hints, post-task diffs, or any source unavailable to a
normal CHIPS invocation.

### 3.2 Isolation and Fairness

- Both arms start from the same immutable repository revision and dependency lock state.
- Each arm receives its own clean Git worktree and independent process/session state.
- Both arms use the same model, model settings, tool permissions, environment, time budget,
  token budget, and command allowlist.
- Arm order is randomized or counterbalanced across tasks. A fixed control-first order is
  invalid because cache, filesystem, model, or coordinator warm state can contaminate the
  second run.
- No process, conversation, cache, worktree, database row, or telemetry state may be shared
  between arms unless it is available to both before the experiment starts.
- The evaluator owns the acceptance contract and does not reveal hidden tests or scoring
  truth to either agent.

An experiment that cannot provide two fresh, equivalent agent instances is recorded as a
dry-run of the protocol, not as comparative evidence.

## 4. Task Selection

The first pilot must be a new, bounded feature or bug fix in CHIPS itself. It must have:

- A crisp user-visible requirement and deterministic acceptance conditions.
- At least two repository modules or a meaningful policy/persistence boundary, so context
  selection matters.
- Explicit invariants and negative cases.
- A scope small enough for a fixed budget and independently executable tests.
- No existing implementation, half-completed local implementation, or hidden accepted fix
  in either worktree.

Tasks are rejected when they are trivial single-file edits, depend on unavailable external
  services, are dominated by subjective UI preference, or require unexplained product choices.
The task-specific acceptance contract is written before either agent begins.

## 5. Correctness and Independent Verification

Passing visible tests is necessary but never sufficient. An arm is accepted only if every
mandatory task-specific check passes.

### 5.1 Mandatory Checks

- Targeted task tests and the relevant repository regression suite pass.
- The full suite passes unless a documented, pre-existing environmental failure is isolated
  and demonstrated unrelated to either worktree.
- Hidden acceptance tests prove the stated API, persistence, error-handling, compatibility,
  and negative-case requirements.
- Static checks pass: formatting, linting, and type checking required by the repository.
- The changed-path review finds no unjustified scope expansion, policy bypass, test-only
  implementation, or removal of validation/error paths.
- Every hard constraint in the CHIPS brief is mechanically verified where possible. A rule
  without a mechanical check is explicitly marked advisory and cannot be claimed as proven.

### 5.2 Adversarial Checks

The evaluator adds task-specific checks designed to reject plausible but incorrect changes:

- Invalid inputs, missing data, duplicate requests, boundary values, and invalid state
  transitions.
- Idempotency, ordering, retry, timeout, and failure-closed behavior where applicable.
- Dependency failure, failed persistence, stale state, and recovery behavior where the task
  crosses those boundaries.
- Compatibility with existing callers and public contracts.
- Attempts to satisfy a happy-path test while violating the stated invariant.

The same adversarial suite runs against both arms. Agents never grade themselves. The
verifier records the test, static-analysis, and artifact evidence separately from an agent's
completion claim.

### 5.3 Property-Based Testing

Where a task has generative invariants, the evaluator owns property tests using Hypothesis.
Properties and seed policy are defined before the run. Suitable properties include:

- Idempotency and retry equivalence.
- Ordering independence and deterministic canonicalization.
- Input normalization and path/identifier stability.
- Monotonicity, conservation, and state-transition invariants.
- Failure-closed behavior when an expected artifact or dependency is unavailable.

Both arms run the same property suite, including any stored minimal counterexamples. The
agent may add tests, but evaluator-owned properties remain authoritative.

### 5.4 Targeted Mutation Testing

Mutation testing validates the sensitivity of the evaluator-owned tests. It is targeted to
the task-critical production modules and invariants, not the full repository.

Before the run, define the high-risk mutation classes relevant to the task, such as inverted
conditions, removed validation, altered boundary comparisons, ignored failures, and skipped
persistence. A candidate is rejected when an agreed high-risk mutant survives. A raw
repository-wide mutation percentage is not an acceptance metric: it is expensive, noisy, and
encourages superficial tests.

Mutation tests run against each candidate's implementation using the evaluator-owned
acceptance and property suites. They do not rely solely on tests authored or modified by the
agent.

## 6. Measurement Contract

Correctness is the primary outcome. Cost measures are reported only for accepted arms, or
clearly labeled diagnostic when an arm is rejected.

| Metric | Definition | Use |
| --- | --- | --- |
| Accepted | All mandatory verification and adversarial checks pass. | Primary outcome. |
| Completion time | Wall-clock time from task dispatch to agent stop. | Efficiency diagnostic. |
| Token use | Input, output, cached, and total tokens reported by the harness. | Context-economy diagnostic. |
| Tool calls | Count by tool and total. | Navigation/execution cost. |
| Tool errors | Failed calls, command non-zero results, and retries, classified by cause. | Friction diagnostic. |
| Repair loops | Distinct edit -> verify failure -> corrective edit cycles. | Rework diagnostic. |
| Changed paths | Production and test paths changed, compared with task justification. | Scope-control diagnostic. |
| Verification evidence | Tests executed, properties exercised, mutations killed/survived, static results. | Auditability. |

Metrics are captured by the agent harness and verifier, never inferred from narrative text.
Missing telemetry is reported as unavailable; it is not replaced with estimates.

## 7. Evidence Persistence and Purity

The experiment persists immutable inputs and outcomes sufficient to reproduce the result:

- Task text, repository revision, dependency lock identity, arm assignment, model/harness
  configuration, and budget.
- The exact CHIPS brief presented to treatment, including source artifact identities.
- Agent telemetry, command/test evidence, verification artifacts, and changed-path summary.
- Acceptance contract version, property seeds/counterexamples, and mutation configuration.

Compression may be used for agent-facing projections, but the evaluator, gates, replay, and
audit paths resolve lossless source artifacts. No outcome, score, verifier result, or
regression signature may use compressed text as its source truth. A dereference failure is a
fail-closed verification failure, not a warning.

## 8. Interpretation Rules

- A single task is a pilot, not proof of general usefulness.
- A treatment win requires accepted correctness and a predeclared improvement in at least one
  cost or scope-control measure without a regression in another mandatory measure.
- If control passes and treatment fails, diagnose whether the failure is caused by the brief,
  retrieval, compression, conflicting constraints, or harness contamination before changing
  CHIPS.
- If both arms pass with similar cost, report no demonstrated value for that task.
- If treatment exposes that high-level task input cannot identify candidate repository files,
  record candidate discovery as the product gap. Do not mask it by adding manually chosen
  files to only the treatment arm.
- Codex review can identify design risks and test gaps, but it is secondary evidence and
  cannot override deterministic acceptance failure.

## 9. Pilot Deliverables

The first experiment is complete only when it produces:

1. A task-specific acceptance contract and adversarial test plan written before dispatch.
2. A persisted CHIPS brief compiled from the pre-task state.
3. Two isolated, equivalently configured agent runs.
4. Independent verifier output for both worktrees, including property and targeted mutation
   results when applicable.
5. A concise comparison report that distinguishes measured facts, unavailable telemetry,
   failures, and conclusions.

## 10. Rollout Beyond the Pilot

After the pilot, repeat the protocol across a small task set containing at least one new
feature, one bug fix, and one design/architecture decision with a deterministic deliverable.
Only repeated, independently verified results justify claims about CHIPS usefulness or
changes to retrieval, ranking, compression, or learning policy.

## 11. Current Readiness

CHIPS has a hardened historical replay harness: it creates isolated worktrees,
requires fresh runners or externally identified fresh sessions/evidence stores,
counterbalances arm order, and preserves observed token, tool-error, and
repair-loop telemetry without converting unavailable data to zero. This is useful
regression and reproducibility infrastructure, not proof that CHIPS improves new
engineering work.

The required forward-looking pilot remains incomplete, but its dispatch and
evidence foundations now exist. A `ForwardTask` excludes accepted-change truth,
binds an exact persisted brief identity and base revision, requires verifier-cited
property/mutation evidence when the acceptance contract calls for it, and
counterbalances four isolated arms while rechecking each worktree revision.
The runtime boundary includes a tenant-scoped persisted-brief resolver, a Codex
CLI JSONL session factory with arm-specific prompt construction and fail-closed
process handling, and append-only artifacts for both the exact treatment brief
and pilot manifest.

The remaining work is execution, not a missing abstraction: select a clean new
task and its independent acceptance/property/mutation/changed-path contract,
then run two fresh Codex sessions with outbound model access. The local runtime
must be able to reach the Codex service; a failed or incomplete CLI turn is
recorded as failed telemetry and cannot be comparative evidence. Historical
accepted revisions remain evaluation truth only and must not be relabeled as a
new-feature experiment.

### 2026-09-14 Pilot Preflight

The first forward-task contract is frozen as
`data/evaluation/forward_pilot_file_signals_not_provided_contract.md` against
the local evaluator snapshot `13c3f88`. That immutable commit was created from
the current tested working-tree source state, excludes the evaluator-only
contract, and contains no `not_provided` implementation. It exists only in a
temporary evaluation clone; the shared branch and its history were not changed.
This supersedes a discarded `4b52cd0` preflight: that older revision supported
only Ollama while the configured local provider is E5. No agent arm has been
dispatched and no comparison result is claimed until the new snapshot is
re-harvested and produces a persisted treatment brief.

High-level candidate-file discovery is implemented in the compiler: absent caller paths are
seeded from semantic commit memories and verified through raw Git file signals. It has been
runtime-calibrated against a configured E5-backed CHIPS corpus: relevant semantic memories
and structural symbols were retrieved from a high-level task without manually supplied paths.
This is retrieval evidence only, not a demonstrated agent-value result. No manual candidate
paths may substitute for the forward-pilot proof.
