# CHIPS Usefulness Readiness Audit

## Scope And Evidence Standard

This audit evaluates the completion requirements in
`08_09_usefulness_completion_goal.md`. A passing unit test proves only its
specified deterministic behavior. A database, external verifier, or deployment
claim is not complete until it has been exercised against its configured
runtime dependency.

Status values:

- `implemented`: source and focused deterministic tests exist.
- `runtime-unproven`: implementation exists but its required runtime proof has
  not been run against a configured dependency.
- `deferred`: the capability has no trigger evidence and must not be built.

## Program 1: Harvester Recovery And Lifecycle

| Requirement | Status | Evidence / remaining proof |
| --- | --- | --- |
| Fenced lifecycle, heartbeat, explicit replay, blocked manual resume | implemented; database-proven | `harvester/status_repository.py`, `recovery_controller.py`, lifecycle unit tests, and the 2026-09-10 disposable-PostgreSQL proof. |
| Replay checkpoint and status success cannot diverge | implemented; database-proven | `HarvesterStatusRepository.finalize_replay()` updates both records in one transaction; focused unit and composed database tests passed on 2026-09-10. |
| Raw-commit replay idempotency and derived rebuild identity | implemented; database-proven | raw truth remains separate from projections. On 2026-09-11, a focused fixture rebuilt defect corpus, co-change pairs, file signals, and snapshots from `cortex_git_commits` on a freshly migrated disposable PostgreSQL instance, with exact equality to the original derived rows. |
| Read-only health reports recovery state | implemented; database-proven for projection rebuild failure | `describe_harvester_health` unit coverage covers absent truth, failed, stale, replaying, blocked, and lease expiry. The explicit `python -m chips.ops.rebuild_harvester_projections` operation records rebuild lifecycle through the existing fenced status row; an injected atomic rebuild failure is durable and surfaces `rebuild_derived_projections` as the operator action. |
| Daemon/provider interruption rollback and retry | database-proven with injected provider fault and native transport failure; real E5 ingestion, retrieval, and re-embedding-proven; unplanned provider outage-unobserved | A fresh pgvector proof injects an embedding `OSError` after ingestion starts, verifies transaction rollback plus durable failed lifecycle, then verifies exactly-once convergence on retry. On 2026-09-12, the real `intfloat/multilingual-e5-base` service processed a real disposable Git commit through `GitReader`, the default extractor, `HarvesterDaemon`, canonical tagged persistence, readiness validation, and same-space retrieval on a fresh revision-`032` database. The same configured provider rebuilt a valid legacy-space vector through `MemoryReembedder`; the target-space corpus completed and a second bounded run processed zero records. A released local port then produced a native `httpx.TransportError` through the actual E5 adapter: raw and derived writes rolled back, lifecycle state failed without an active lease, and retry through the real endpoint converged exactly once. The complete harvester suite subsequently passed (`522 passed`) on a fresh configured pgvector runtime. This is controlled transport evidence, not an observed unplanned E5 service outage. |

## Program 2: Verifier-Driven Learning And Outcome Closure

| Requirement | Status | Evidence / remaining proof |
| --- | --- | --- |
| Versioned, lossless `VerificationResult` | implemented | schema v3 writer with v1/v2 readers, immutable artifact IDs, deterministic failure signature, and unavailable/inconclusive handling. |
| Existing-source adapters fail closed | test and static-finding adapters operationally proven end-to-end; rule and trace contracts implemented, runtime-unproven | On 2026-09-11, a real focused pytest command was captured as a lossless `test:<sha256>` artifact, persisted, resolved, and recorded through the accepted lifecycle on disposable PostgreSQL. On 2026-09-12, the real MCP feedback module resolved an immutable test artifact and persisted the same canonical outcome. The local Pyrefly CLI then produced an observed type finding that CHIPS converted to a failed check, immutable `static_finding` artifact, rejected verification lifecycle, and pending human-review candidate on a fresh revision-`032` database. Pyrefly source/configuration paths are project-relative POSIX values; absolute and parent-traversal inputs are rejected, and the real diagnostic payload is asserted not to contain the workspace root. Every test, static finding, rule, and trace observation derives its artifact ID from deeply frozen JSON evidence. No OTLP query endpoint, GoRules/JDM executable, rule artifact, or observed rule result is configured, so trace/rule runtime proof remains blocked on those external sources. |
| Append-only outcome lifecycle | implemented; database-proven | Repository lifecycle tests and the 2026-09-12 real MCP feedback proof persist `submitted -> verifying -> terminal`, with lossless artifact IDs attached only at the completed terminal state. The public MCP boundary now has disposable-PostgreSQL proof for accepted, rejected, inconclusive, and verification-unavailable terminal results. Rejected results require a persisted rejected hypothesis and create a pending candidate; unavailable results remain distinct from an unavailable check. |
| Accepted outcomes produce immutable learning replay inputs | implemented; database-proven | `LearningReplayRepository` records decision policy version, policy snapshot, and lossless verifier payload; database persistence passed on 2026-09-10. |
| Outcome replay is deterministic | implemented; database-proven | idempotent retry, replay reconciliation, and migrated database rows passed on 2026-09-10. |

## Program 3: Reliable Regression Prevention

| Requirement | Status | Evidence / remaining proof |
| --- | --- | --- |
| Candidate originates only from deterministic rejected outcome | implemented | outcome repository validates rejected hypothesis authority and uses durable payloads only. |
| Human promotion is required | implemented; database-proven | candidates stay pending until review; migrated database fixtures passed on 2026-09-10. |
| Active constraints inject deterministically | implemented; database-proven | Scope matching, precedence, rendering, deduplication, and structured contradiction have focused tests; the database regression fixture proves a promoted constraint reaches a later matching brief while an unrelated brief remains unaffected. |
| Linked existing constraint promotion is safe | implemented | supplied ID is active-row locked, tenant-scoped, and committed with candidate review; invalid links fail closed. |
| Retirement/supersession preserve auditability | implemented; database-proven | repository and append-only audit migration fixtures passed on 2026-09-10. |
| Regression replay from a verified incident | database-proven with a real Pyrefly static verifier; rule/trace-source replay-unproven | On 2026-09-12, a real Pyrefly invalid-assignment finding became an immutable artifact, rejected verification result, pending candidate, human-approved learned constraint, and evidence item in a later matching brief on a fresh revision-`032` database. The combined verifier/outcome/candidate/builder proof passed (`84 passed`). A GoRules/JDM or OTLP trace-origin incident replay remains unproven because those sources are not configured. |

## Program 4: Deferred Capabilities

| Capability | Status | Required next evidence |
| --- | --- | --- |
| Dolt versioned harvester truth | deferred | a recorded load-bearing point-in-time/delta/branch requirement that the current storage boundary cannot serve. |
| Graph and Refinery | deferred | two confirmed incident failures of ranked plus structural retrieval under the evidence budget. |
| Federation | deferred; repository-qualified raw-Git preparation database-proven | Federation still requires two proven repositories plus one approved cross-repository query that export/import cannot serve. On 2026-09-14, a fresh PostgreSQL database migrated through revision `035` proved that scoped raw Git facts persist their repository/tenant identity, scoped source-path reads cannot observe another repository's facts, and a SHA cannot be reassigned across scopes. This is single-repository boundary preparation, not federation evidence. |
| Production gate | shadow-only; immutable labels and human adjudication persistence database-proven; metrics unpopulated | Shadow durability labels are first-write-wins. `shadow_gate_metrics` calculates false-positive/negative rates only from unanimous human adjudications, excluding unknown and contested decisions. Migration `032` persists tenant-scoped immutable review artifacts only for already-labeled tenant decisions and rejects unresolved artifact IDs. Migration `033` prevents repeat submissions by the same reviewer for the same decision from inflating metrics: an exact retry is idempotent and a changed retry is rejected. Migration `034` links validated external artifacts to briefs and rejects a review artifact unless it maps to the reviewed decision's brief. Feedback commits outcome/lifecycle and artifact links atomically, so failed linking cannot leave an unverifiable outcome. Semantic relevance remains reviewer-attested, and reviewer identity is not authenticated. A real reviewed population plus an enforceable review-identity contract remains required before any promotion. |

## Exit Sequence

1. Preserve the explicit disposable-PostgreSQL discipline used by the completed
   revision-`033` runtime proofs; do not enable an implicit container fallback.
2. Re-run the migration/lifecycle/replay matrix when schema or persistence code
   changes; the current baseline has already exercised the configured database
   path.
3. Run a real external verifier adapter against an observed rule or trace
   source and capture its lossless artifacts.
4. Extend the database-proven regression replay from source outcome through
   human review to a later matching brief with a real external verifier source.
5. Only after those results are present, reassess the production-gating
   trigger. Deferred capability triggers remain evidence-driven.

## Current Verdict

The single-repository usefulness implementation is materially advanced but is
not production-ready. Its remaining blockers are runtime evidence, not a
license to replace explicit proof with broader unit-test claims.

## Latest Database-Enabled Baseline

On 2026-09-12, the complete suite against an explicit disposable pgvector
PostgreSQL instance migrated through revision `032` passed with `1942 passed,
5 skipped, 1 warning` in `263.06s`. The run enabled real E5 re-embedding and
the real Pyrefly adapter;
the skips remain explicit unconfigured capability gates rather than synthetic
results. The warning was external `python_multipart` deprecation noise. This
run includes migration `032`'s shadow-gate review persistence and the declared
Pyrefly command path. These results are strong
database evidence, not proof of unavailable external rule, trace, telemetry,
or live-provider interruption sources.

The run also caught and corrected an outcome-lifecycle regression: the brief
scope used for a rejected-hypothesis constraint candidate is now read only in
the candidate branch. A malformed candidate source row fails closed with a
specific error rather than producing an accidental tuple-index exception;
non-candidate outcomes do not depend on candidate-only provenance fields.

## Latest Live Database Proof

On 2026-09-10, a dedicated disposable PostgreSQL 16 + pgvector instance was
migrated through revision `029`. `tests/db` then passed with `55 passed` in
82.08 seconds. The proof also exposed and corrected a false isolation claim in
the database fixture: repository commits survive connection rollback, so the
fixture now truncates only `cortex_*` application tables between tests. The
full suite is therefore repeatable on a shared disposable endpoint; external
verifier/provider proof remains a separate completion gate.

## Latest Operational Verifier Proof

On 2026-09-11, `TestCommand` executed a real focused pytest command through
the shell-free verifier adapter. Its complete stdout/stderr and exit status
were stored as an immutable content-addressed `test:<sha256>` artifact, then
resolved by `BriefOutcomeRepository.record_with_ack()` to produce an accepted
append-only verification lifecycle. The proof used a freshly migrated,
disposable PostgreSQL 16 + pgvector instance. The trusted-runner coordinator
now performs that sequence directly: it persists frozen adapter observations
before assembling the canonical result that the existing feedback boundary
records. This closes the test-command adapter and coordinator gate only; rule
and trace adapters remain separately unproven.

## Latest Harvester Rebuild Proof

On 2026-09-11, a freshly migrated disposable PostgreSQL 16 + pgvector
instance ran
`tests/harvester/test_git_ingestion.py::test_all_derived_tables_are_rebuildable_from_git_commits`.
The test captured raw commits, generated every current derived projection,
cleared the projections, rebuilt exclusively from `cortex_git_commits`, and
verified exact equality for defect corpus, co-change pairs, file signals, and
historical signal snapshots. This closes the database proof for raw-truth
rebuild identity; interruption across a real harvester daemon and provider
remains a separate runtime gate.

## 2026-09-12: Embedding-Space Integrity And Activation Safety (Implemented, Partially Runtime-Proven)

- E5 query and document vectors now carry a complete, canonical embedding-space
  identity: provider, model, version, dimensions, metric, normalization, and
  prefixes. Semantic retrieval filters strictly to the requested identity, so
  matching dimensions alone cannot mix legacy and E5 vectors.
- The strict CHIPS E5 adapter has executed real query and document embeddings
  against the locally running `intfloat/multilingual-e5-base` provider at the
  configured 768 dimensions and version `1.0.0`. On 2026-09-12,
  `tests/harvester/test_daemon_runtime_e5.py` then proved the complete live
  daemon path on a fresh revision-`032` pgvector database: a real disposable
  Git commit through `GitReader`, default extraction, document persistence with
  canonical space identity, readiness acceptance, and same-space semantic
  retrieval (`2 passed`). The harvester suite plus the fixture-collision
  regression test passed (`522 passed`). This does not prove an E5 outage or
  partial response during a live daemon run.
- The harvester rejects a partial provider batch before it assigns any vector
  or persists any memory. The E5 HTTP adapter likewise rejects a successful
  response with a vector count different from its request count. Both failures
  are explicit contract errors rather than lossy `zip` truncation.
- The MCP bus uses the configured embedding-provider factory. E5 startup is
  blocked when an active corpus has any unconverted memory, and reports an
  actionable error when migration `030` is absent. Empty new corpora and fully
  re-embedded corpora are allowed.
- `python -m chips.ops.reembed_memories` provides a resumable explicit
  re-embedding operation. It commits completed batches with the target
  identity, reselects incomplete target-space rows, uses content
  compare-and-swap so a concurrent source edit cannot receive a stale vector,
  and refuses a provider without an explicit embedding-space identity.
- Focused provider, daemon, repository, activation, and operator tests pass;
  the complete offline suite previously passed with `1659 passed, 178 skipped`.
  A chosen corpus re-embedding run and live-provider interruption recovery
  remain runtime-unproven.

## 2026-09-16: PostgreSQL 17 + Pgvector Verification Recovery

- The workstation PostgreSQL 17.4 installation now has the official pgvector
  0.8.6 server extension installed. A user-owned disposable server on port
  5548 created and reported `vector` 0.8.6 successfully.
- Against that live database, the targeted verifier durability suite passed
  (`32 passed`) and the complete repository suite passed (`2065 passed, 11
  skipped, 1 third-party deprecation warning`, 87.89 seconds). This is live
  migration/repository/MCP-path evidence, not merely unit-only evidence.
- The remaining usefulness boundary is forward evaluation: an immutable clean
  task baseline, evaluator-owned ordinary-check preflight, and a real
  counterbalanced coding-agent dispatch. No comparative usefulness claim has
  been established yet.

## 2026-09-16: Live E5 Daemon Lifecycle Evidence

- The real E5 integration suite ran against the pgvector-capable disposable
  database and the local `intfloat/multilingual-e5-base` endpoint at port
  38002: `4 passed` in 22.94 seconds.
- It proves actual GitReader/default-extractor ingestion, strict embedding
  identity persistence and retrieval, resumable re-embedding convergence, and
  transport-failure rollback followed by a successful identical retry.
- Program 1 retains only the separately bounded replay-controller interruption
  proof. The forward usefulness experiment remains unproven until a valid
  pre-feature baseline passes its evaluator-owned preflight.

## 2026-09-16: Raw-Truth Rebuild Reconfirmation

- `tests/harvester/test_git_ingestion.py` passed live (`14 passed`, 17.77
  seconds) after rebuilding all derived signal projections from raw commits.
  This confirms that defect corpus, co-change pairs, file signals, and
  snapshots remain derived/reconstructable rather than hidden source truth.

## 2026-09-16: Live Outcome And Constraint Closure

- The deterministic test-execution artifact flow passed on the live
  pgvector-backed database, including append-only accepted-outcome lifecycle
  evidence (`1 passed`).
- The verifier-bad candidate-promotion flow passed (`1 passed`), as did the
  complete reviewed-regression future-brief injection and supersession fixture
  (`1 passed`). This is live proof that hard constraints remain human-approved
  and auditable, not automatically learned.

## 2026-09-16: Forward Pilot Baseline Compatibility Gap

- The durability pilot preflight was exercised against a fresh task-scoped
  database and a clean pre-feature source. It failed before dispatch because
  that source's `build_daemon` accepts only legacy Ollama arguments while the
  evaluator is explicitly E5-backed. The adapter now preserves frozen-child
  stderr, making the incompatibility actionable.
- The next valid forward task must have a clean pre-feature baseline with the
  same declared embedding-provider contract. The evaluator will not silently
  downgrade provider identity to make an old source run.

## 2026-09-16: Recovery Persistence Runtime Proof

- `tests/db/test_harvester_daemon_recovery_db.py` passed (`1 passed` in
  0.89 seconds) against the configured disposable PostgreSQL 17 + pgvector
  endpoint at `127.0.0.1:5548`. It proves daemon embedding-provider rollback
  and exactly-once convergence on retry; it is not a replay-controller test.
- `tests/db/test_harvester_status_repository.py` and
  `tests/db/test_harvester_replay_checkpoint_repository.py` then passed
  (`10 passed` in 2.89 seconds) on the same endpoint. Together these prove
  terminal checkpoint persistence, atomic owned replay finalization, and stale
  lease fencing against durable database state.
- The recovery-controller decision flow itself remains deterministic unit proof
  over those runtime-proven storage primitives. This distinction is retained
  deliberately: no claim is made that an external process interruption invoked
  the controller in production.

## 2026-09-16: Replay-Controller Failure Boundary Runtime Proof

- `tests/db/test_harvester_recovery_controller_db.py` passed (`1 passed` in
  0.54 seconds) against PostgreSQL 17 + pgvector. It composes the real
  `HarvesterRecoveryController`, status repository, and checkpoint repository
  with an injected replay transport interruption.
- After the checkpoint becomes durable, the interruption is rethrown as a
  contextual `RuntimeError` retaining the original `OSError` cause. The owned
  lease transitions to `blocked`, `active_run_id` is cleared, and the checkpoint
  is durably `failed` with `manual_resume_required` remediation.
- This is an injected replay-execution boundary proof over real persistence.
  It does not claim live process-crash, malformed-cursor, or every-lifecycle-
  boundary coverage; those remain distinct completion requirements.
- The same fixture now proves stale-active-lease recovery (`2 passed` in 0.66
  seconds): an expired real status heartbeat is fenced to `blocked` before the
  replay daemon can be called, with the explicit `manual_repair` result and
  remediation reason. The composed recovery database suite passed (`12 passed`
  in 2.54 seconds); Pyright reports zero diagnostics for the new fixture.
- It also proves bounded replay success (`3 passed` in 0.83 seconds): the
  controller invokes the replay daemon with `finalize_status=False`, then the
  owned durable status and its checkpoint reach the same `succeeded` terminal
  state. This is the success counterpart to the interruption and stale-lease
  paths, not evidence for malformed revision semantics or an unplanned outage.
- Explicit manual resume is also database-proven (`4 passed` in 1.10 seconds):
  a blocked status stays inert until `resume_blocked()` receives an
  operator-approved `ReplayRequest`; the resumed replay then reaches matching
  durable `succeeded` status and checkpoint state. Pyright remains clean.
- The composed recovery matrix (`15 passed` in 2.99 seconds) covers daemon
  rollback/retry, controller replay success, replay interruption, stale-lease
  fencing, explicit manual resume, checkpoint lifecycle, and status ownership.
- The initial `uv` invocation could not refresh the shared `.venv/lib64`
  symbolic link because of a Windows access denial. The same test passed via
  the configured CPython 3.13 interpreter; this is a virtual-environment
  harness defect, not an application or database failure.
