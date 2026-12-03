# CHIPS Usefulness Completion Goal

## Mission

Prove that CHIPS materially improves single-repository coding work before
expanding its user, authentication, tenancy, or deployment surface. The goal
is complete only when CHIPS can recover harvester history safely, verify coding
outcomes with deterministic evidence, prevent verified regressions from being
repeated, and make evidence-based decisions on its deferred versioned-truth,
graph/refinery, federation, and production-gating capabilities.

Authentication and tenancy are intentionally out of scope for this goal. They
remain a later productization program and must not block proving usefulness.

## Non-Negotiable Rules

- Remain single-repository until the usefulness loop passes its proof gates.
- Raw repository facts are truth. Corpora, co-change, scores, assays, graphs,
  compression artifacts, and memory rankings are derived projections.
- A projection is rebuildable or explicitly labeled incomplete. It must never
  silently become evidence-grade truth.
- Gates, assays, audits, and verifier outcomes resolve lossless source
  artifacts at point of use. Compressed projections are agent-facing only.
- No LLM judge, online exploration, or automatic constraint activation may
  determine correctness or promote a hard constraint.
- Every slice is test-first, single-purpose, reversible where possible, and
  adversarially reviewed before it is treated as complete.

## Program 1: Harvester Recovery And Lifecycle Proof

### Objective

Make repository ingestion restart-safe, observable, idempotent, and operable
after interruption without duplicating raw history or corrupting derived
signals.

### Deliverables

1. Define one lifecycle state machine: `idle`, `running`, `replaying`,
   `blocked`, `succeeded`, and `failed`; document legal transitions, actor,
   timestamp, attempt number, cursor, failure reason, and remediation.
2. Persist a lease/heartbeat and replay checkpoint separately from raw commit
   storage. A stale lease must become an explicit recoverable condition, never
   silently remain `running`.
3. Make ingestion idempotent at raw-commit identity level. Replaying a range,
   process restart, or duplicate delivery must converge on the same raw facts.
4. Make all signal/corpus projections rebuildable from raw commit truth using
   versioned extraction rules. Add rebuild-identity tests.
5. Expose read-only harvester health with status, age, cursor, replayability,
   reason, operator action, and recoverability status. It must not pretend an
   automated controller exists before one does.
6. Build a bounded replay controller only after the state-machine and
   idempotency tests are green. It must use a lease, explicit range, maximum
   attempts, exponential backoff, operator-visible block state, and manual
   resume/reset action.

### Completion Gate

- Injected interruption at each lifecycle boundary recovers or blocks safely.
- Replaying the same range twice yields byte-equivalent raw identities and
  equivalent rebuilt projections.
- Stale lease, malformed cursor, extraction failure, and partial rebuild are
  visible through the health surface with an actionable remediation.
- A clean full verification run proves migration, repository, MCP, and
  integration paths. Until the environment is stable this remains explicitly
  unverified, not complete.

## Program 2: Verifier-Driven Learning And Outcome Closure

### Objective

Turn a brief or hypothesis into a closed, evidence-backed outcome instead of a
one-way prompt artifact.

### Deliverables

1. Define a versioned `VerificationResult` contract containing outcome status,
   deterministic checks run, immutable source/evidence IDs, execution metadata,
   failure signature, and explicit `unknown`/`inconclusive` states.
2. Add deterministic verifier adapters for existing sources only: focused
   tests, declared rule checks, static findings, and trace expectations when
   available. An unavailable source is recorded as unavailable; it is never
   synthesized.
3. Add an outcome state machine: `submitted -> verifying -> accepted | rejected
   | inconclusive | verification_unavailable`. Transitions are append-only and
   source-linked.
4. Link a verified outcome to its brief, hypothesis, evidence bundle,
   constraints, touched symbols, and checks. Reject unknown/unstable evidence
   references at write time.
5. Route rejected or regression-causing proposals to a human review queue as
   `ConstraintCandidate`; only explicit operator approval activates a learned
   constraint. Retiring a constraint also remains human-confirmed.
6. Route accepted outcomes to reversible memory-feedback scores only. Preserve
   policy version, weights, and reward inputs so every decision can be replayed
   exactly.
7. Build an incident/regression replay: a known failure must produce the same
   relevant warning/constraint on a later matching brief, with provenance.

### Completion Gate

- A passing, failing, unavailable, and inconclusive verification each produce
  a distinct, durable, queryable outcome with lossless provenance.
- A verified regression cannot silently reactivate: it is either blocked by an
  active human-approved constraint or explicitly reported as unresolved.
- Outcome replay from the same artifacts and policy version is deterministic.
- No learning input originates from compressed text, an unverified inference,
  or an automatic LLM judgment.

## Program 3: Reliable Regression Prevention

### Objective

Make the system compound lessons without turning uncertain patterns into
permanent policy noise.

### Deliverables

1. Implement deterministic scope matching, target matching, conflict
   precedence, and idempotent active-constraint deduplication.
2. Render active constraints verbatim in the hard layer of a brief and persist
   exactly which constraints were injected.
3. Compute contradiction only from structured targets, declared violations,
   and constraint kinds; prose-to-prose semantic judgment remains out of path.
4. Build human review workflows for candidate creation, approval, retirement,
   supersession, source references, and audit history.
5. Add regression fixtures proving that a prohibited edit target is detected,
   a valid alternative is not falsely blocked, and a superseded rule ceases to
   apply while remaining auditable.
6. Add noise controls: candidate deduplication, explicit reason/source
   requirements, candidate status separation, and no silent hard-list caps.

### Completion Gate

- A verified negative outcome produces a reviewable candidate, never an
  automatic hard constraint.
- Approval reliably changes matching future briefs; retirement/supersession
  reliably stops injection.
- Constraint precedence is deterministic and test-covered across policy,
  learned constraints, and allowed edits.
- The outcome-to-candidate-to-constraint trace is reconstructable without a
  conversation transcript.

## Program 4: Deferred Capability Decision Lanes

These capabilities are in scope, but implementation begins only when the
specified observable trigger is present. This preserves full product scope
without building platforms ahead of their consumers.

### Dolt: Versioned Harvester Truth

**Trigger:** the recorded `wants-versioning` log contains a load-bearing
requirement the Postgres harvester adapter cannot serve cleanly: point-in-time
assay reconstruction, delta-signature comparison, or branch-and-compare.

**Autonomous work before trigger:** preserve a narrow store interface, prove
raw-vs-derived rebuildability, and record every versioning-shaped request.

**Spike gate:** replay a representative raw-history slice into Dolt, prove
identity/rebuild equivalence, compare point-in-time reconstruction and
branch-and-compare against the actual consumer, then decide retain Postgres,
adopt split-store Dolt, or defer. Dolt never replaces operational context,
brief, memory, or vector storage by default.

### Graph And Refinery

**Trigger:** at least two confirmed incidents show that ranked retrieval plus
structural paths cannot reconstruct the causal code/rule/workflow path within
the evidence budget.

**Autonomous work before trigger:** retain stable symbol IDs, trace/rule
provenance, and per-incident causal-path artifacts. Do not build a persistent
graph merely to prepare for one.

**Spike gate:** assemble ephemeral incident subgraphs from existing truth,
measure retrieval/verification gain against the baseline, then decide whether
to retain ephemeral assembly, introduce a graph projection, or defer.

### Federation

**Trigger:** two independently proven repositories need shared, explicitly
approved learning with a concrete cross-repository query that cannot be served
by export/import.

**Autonomous work before trigger:** keep evidence IDs repository-qualified,
avoid global assumptions, and prove usefulness in one repository. No shared
memory, shared policy, or shared raw history is created.

**Spike gate:** demonstrate a read-only federated query with provenance,
isolation, deletion/rebuild semantics, and a measurable benefit over explicit
export/import.

### Production Gating

**Trigger:** Program 2 has deterministic verifier outcomes, Program 3 has
proven human-approved regression prevention, and false-positive/false-negative
rates are measured from sufficient outcome data.

**Autonomous work before trigger:** run shadow-only decisions, record would-
block evidence, and measure impact. No workflow is blocked.

**Promotion gate:** define a narrow, reversible, fail-closed gate for one
high-assurance operation; prove rollback, override audit, verifier freshness,
and error-budget safety before any broader enforcement.

## Autonomous Execution Order

1. Audit and finish lifecycle-state tests and migration compatibility.
2. Add lease/checkpoint/idempotency/rebuildability tests, then minimum code.
3. Add failure-injection and replay-controller tests, then bounded controller.
4. Define `VerificationResult` and outcome state-machine tests, then storage
   and repository implementation.
5. Implement deterministic verifier adapters and durable outcome linkage.
6. Close candidate/constraint workflows and regression replay fixtures.
7. Add decision/outcome replay and offline-only learning logs.
8. Maintain the deferred capability trigger log; run only the spike whose
   trigger has factual evidence.

## Autonomy Boundaries

Work may proceed independently for all additive, reversible, single-repository
implementation and test slices in Programs 1-3. Stop and request direction only
for destructive migrations, new always-on/external services, a change to
evidence identity or public MCP compatibility, automated enforcement, or a
deferred-capability trigger that has fired.

## Status Recording

Each completed slice must update the execution board with:

- implemented behavior and source-of-truth boundary;
- tests added and actual verification performed;
- known failure modes and recovery behavior;
- trigger evidence added or absent;
- whether the slice is complete, blocked, or runtime-unverified.

Deferred-capability trigger evidence is recorded in
`docs/08_09_deferred_capability_trigger_log.md`; absence of an entry means the
capability remains deferred.

The current requirement-by-requirement evidence boundary is maintained in
`docs/08_09_usefulness_readiness_audit.md`. It is an audit, not a substitute
for the runtime completion gates.

## Execution Record

### 2026-09-10: Harvester Health Recovery Audit (Implemented, Runtime-Unproven)

- Health derives freshness only from the latest raw-commit cursor and derives
  liveness only from persisted fenced run status and lease heartbeats. It does
  not infer process existence from arbitrary row mutation.
- The read-only health surface separately reports absent raw truth, failed
  ingestion, stale truth, active replay, expired replay lease, and blocked
  manual repair with an explicit operator action and replayability state.
- No implementation defect was found in this audit. The remaining Program 1
  evidence is the live interruption/replay proof against a disposable database
  and configured harvester dependencies; it cannot be replaced by unit tests.

### 2026-09-10: Supplied Constraint Promotion Hardening (Implemented, Runtime-Unproven)

- A human reviewing a candidate may still promote it by creating a new active
  constraint in the same transaction, or may link an existing active one.
  The latter path now verifies that the supplied constraint exists, remains
  active, and belongs to the candidate tenant before the candidate can become
  `promoted`; the active row is locked and candidate review commits in the
  same transaction.
- A missing, retired, superseded, or cross-tenant supplied constraint fails
  closed before candidate review. This prevents an arbitrary UUID from
  creating false regression-prevention provenance.
- Focused unit proof covers the new rejection path together with outcome and
  review-queue behavior. Database-backed promotion/replay fixtures remain
  required for the final runtime completion gate and were not run without an
  explicitly configured disposable PostgreSQL endpoint.

### 2026-09-08: Fenced Recovery Controller (Partially Runtime-Proven)

- `08_09_harvester_lifecycle_contract.md` now defines the implemented
  `idle`/`running`/`replaying`/`failed`/`blocked`/`succeeded` transitions,
  actors, fenced lease guards, checkpoints, and the distinction between health
  projection and process truth.
- Harvester runs now carry a fenced `run_id` and a dedicated heartbeat writer.
  A stale owner cannot heartbeat, terminalize, or block a newer run. Active
  lease liveness is derived only from `last_heartbeat_at`, never from a general
  update timestamp.
- Replay checkpoints persist the explicit Git range, attempt number, terminal
  state, failure reason, and remediation separately from raw commit truth.
  Replay checkpoint and status success are finalized atomically on the status
  repository connection. If either conditional update loses ownership or fails,
  the transaction rolls back; the controller does not attempt to rewrite a
  terminal checkpoint as failed.
- Automatic recovery remains bounded by explicit ranges, failure budget, and
  exponential backoff. Blocked recovery requires an explicit operator range
  through `RECOVERY_START_EXCLUSIVE_SHA`, `RECOVERY_END_INCLUSIVE_SHA`, and
  `RECOVERY_LIMIT`; partial configuration fails before any database connection
  or normal polling starts.
- An expired or missing active heartbeat now has an executable recovery path:
  the controller conditionally fences only the owned stale lease to `blocked`,
  then requires explicit operator resume. A failed fence never falls through
  to replay, and a fresh lease remains untouched.
- Daemon embedding now shares one finite-positive active-lease contract with
  recovery. A real embedder timeout that could consume the whole lease is
  rejected at construction, preventing a synchronous batch from silently
  invalidating its own ownership heartbeat. The shared default is centralized
  rather than duplicated across daemon and recovery controller.
- Database-backed proof now covers replay checkpoint terminal persistence and
  fenced blocked-to-resumed status transitions. Focused unit, migration, and
  database suites have passed in this environment. The pytest cache permission
  warning is environmental and does not affect test results.
- Program 1 is **not complete**: full daemon integration remains
  runtime-unverified because the daemon suite cannot obtain either root
  Postgres or its container backend. The daemon now rejects an embedder timeout
  that could consume its active lease, and controller failure injection proves
  that replay, checkpoint-recording, and status-finalization exceptions block
  the owned lease. No claim is made that interruption has been proven across a
  live embedding provider.
- The test harness now builds its Alembic configuration through
  `build_test_alembic_config`, carrying the same bounded connection timeout as
  its availability probe. It also requires a bounded Docker ping and an
  already-local test image before entering its owned Docker backend. The owned
  backend has an end-to-end readiness deadline and force-removes failed
  containers; a blank URL timeout is normalized, and an opted-in backend that
  fails startup now fails the run instead of silently skipping database tests.
  Root-backed fixtures drop only the UUID-named database they created, never
  every matching test database. Automatic local container creation is
  deliberately disabled unless `CHIPS_TEST_ENABLE_CONTAINERS=1`. Ordinary
  database tests now skip promptly without that opt-in. CI already supplies
  `CHIPS_TEST_DB_URL`, so it retains mandatory database execution without
  relying on the local fallback.
  Unit tests prove URL configuration, Docker admission, deadline-path cleanup,
  and dependency reproducibility. The CI migration step uses the same bounded
  Alembic builder instead of maintaining its own connection configuration.
  Live database behavior remains
  runtime-unverified in this workstation session because no explicit test
  database is available.

### 2026-09-08: Verification Lifecycle Schema Foundation (Incomplete)

- Migration `025` adds `cortex_verification_lifecycle_events` as a separate,
  append-only event store. It has ordered events per verification ID, immutable
  source-artifact and payload fields, an optional terminal outcome link, and
  database constraints separating transitional from terminal events.
- `VerificationLifecycleRepository` permits only `submitted -> verifying ->
  terminal`, and the database rejects update/delete mutation. Both direct and
  acknowledged deterministic outcome writes materialize this chain on the same
  transaction as the final outcome; a lifecycle failure rolls back that write.
- `get_for_brief` reconstructs terminal verification results from the stored
  lossless payload and rejects any payload/state conflict, providing a durable
  lifecycle replay surface. Live asynchronous `submitted`/`verifying`
  visibility remains pending; current terminal submission materializes the
  chain atomically rather than tracking an externally executing verifier.
- Verification payload schema V2 now adds canonical execution metadata and a
  failure signature derived only from failed check IDs and source artifacts.
  V1 payloads remain readable with empty metadata, so historical durable
  outcomes are not invalidated. Pure adapters translate observed test exit
  codes, declared rule evaluations, static-finding presence, and trace
  expectation matches; missing observations map to `unavailable` rather than
  a synthesized result. This is contract/adaptation proof, not proof that an
  external test runner or trace service is live. Check artifact IDs are
  syntactically stable and lossless by contract. The default feedback resolver
  now checks persisted brief evidence before a tenant-scoped immutable external
  artifact registry; registry resolution rechecks the canonical payload hash,
  and unknown or corrupt IDs fail closed before outcome persistence. Migration
  `029` and database-backed append-only behavior remain
  runtime-unverified without an explicit test database.
- Idempotent verified-outcome retries now reconcile a missing lifecycle only
  from the stored lossless payload. A retry with conflicting verification
  metadata or signature fails closed, and an already matching lifecycle is
  left unchanged. Reconciliation inherits the stored brief tenant when a
  legacy retry omits one, preventing a scoped lifecycle chain from being
  mistaken for absent. Focused repository tests cover both `record` entry
  points; database-backed replay proof remains pending an explicit backend.
- The isolated lock-derived environment passes the complete unit suite (`632`
  passed, one explicitly skipped unavailable-backend test). The project now
  constrains FastMCP to MCP 1.x and Pydantic 2.x, so the verified environment
  cannot silently resolve to the incompatible MCP 2 API.
- The compiler suite passes `70` tests in the same environment. Its `33`
  skipped tests are database-backed paths with no explicit backend, and remain
  runtime-unverified rather than being counted toward the live completion gate.

### 2026-09-08: Verified Regression Fixture (Partially Proven)

- A database-backed fixture now proves the required negative path: a
  deterministic rejected outcome creates only a pending candidate; explicit
  human promotion is required before it becomes an active, scope-matching
  constraint; the resulting learned constraint renders into a later brief's
  hard layer. The fixture also proves the pre-review candidate does not affect
  future constraints.
- Migration `027` links deterministic candidates to the exact
  `cortex_brief_outcomes` row that produced them. New verified rejections write
  that provenance atomically; idempotent candidate enqueue may fill a missing
  legacy link once, but rejects a conflicting outcome identity. This removes
  ambiguity when one brief has more than one outcome. Repository validation
  also rejects a source outcome from another brief or tenant, so the foreign
  key cannot be used to attach unrelated provenance.
- This proves the core candidate-to-constraint replay boundary. It does not
  replace a full live brief-build integration run.
- The same fixture now also promotes a replacement constraint, supersedes the
  original known issue, and compiles a third matching brief. It asserts that
  only the replacement reaches the hard layer and that the immutable
  supersession audit links both constraint IDs. This expanded proof remains
  runtime-unproven until `CHIPS_TEST_DB_URL` is available.
- Builder unit coverage proves a rendered learned constraint is paired with its
  persisted `con:<uuid>` evidence item and exact structured target. The hard
  list is therefore an agent-facing projection; the evidence bundle remains the
  lossless provenance record for active learned constraints.

### 2026-09-08: Constraint Supersession Audit (Partially Proven)

- Migration `026` adds `cortex_constraint_supersessions` as a separate,
  append-only audit relation. `ConstraintRepository.supersede` locks both
  constraints, requires an active tenant-matching predecessor and replacement,
  then atomically retires the predecessor and records the human source
  reference. Active scope lookup consequently stops injecting the superseded
  rule without deleting its history.
- The human-approved `supersede_constraint` action is exposed through the
  constraints module, legacy MCP wrapper, tenant-boundary registry, and launch
  manifest. Repository, module, tenant-boundary, and manifest tests pass; the
  package contract now pins `mcp>=1.0,<2` (the implemented FastMCP API line)
  and `pydantic>=2.11.0` (MCP 1.x's declared floor). A fresh isolated locked
  environment using MCP 1.30 and Pydantic 2.13 runs the complete server suite,
  including the supersession wrapper. The pre-existing global interpreter and
  inaccessible `.venv` remain invalid local tooling, but no longer define the
  project's declared or verified runtime contract.

### 2026-09-07: Recovery Foundation (Runtime-Unverified)

- Rebuild now reconstructs all derived harvester projections from the complete
  ordered raw-commit set, matching normal batch-ingestion co-change entropy
  semantics. The rebuild owns one transaction: derived-table clear and all
  replacement writes commit together or roll back together. Regression tests
  pin a multi-partner historical snapshot across rebuild and injected
  projection-failure rollback.
- Fragility completeness provenance is a typed `TypedDict`, with focused tests
  for complete and partial input sets.
- Replay transitions retain existing failure count and reason until success;
  they no longer erase evidence needed for bounded retry or operator diagnosis.
- A pure `RecoveryPolicy`/`decide_recovery` state-decision module now defines
  bounded replay, block, wait, and manual-repair outcomes and fails closed for
  unknown persisted states.
- Program 2 now has a pure `VerificationCheck`/`VerificationResult` contract:
  check provenance requires nonempty source-artifact IDs, outcome derivation is
  deterministic (`accepted`, `rejected`, `inconclusive`, or
  `verification_unavailable`), duplicate check IDs are rejected, and direct
  construction cannot contradict the checks. Its versioned JSON payload
  round-trips deterministically and rejects unsupported schema versions or
  forged outcomes. Persistence, resolver-backed artifact validation, and MCP
  submission are still pending.
- Verifier source validation is now explicit and runtime-unverified:
  `validate_source_artifacts` fails closed unless every cited check artifact
  resolves through a supplied lossless resolver. Repository/MCP integration
  must call this hook before a verification payload becomes durable truth.
- The static lossless-resolution chain is implemented and runtime-unverified:
  versioned `EvidenceBundle` payloads are atomically persisted with briefs,
  `BriefEvidenceBundleRepository` reloads them tenant-scoped and verifies their
  brief identity, and `submit_verification_result` resolves every cited ID from
  that stored bundle before persistence or learning. A missing bundle or
  dangling reference fails closed.
- The first persistence slice is implemented but runtime-unverified: migration
  `019` adds `verification_payload` and the durable `inconclusive` and
  `verification_unavailable` states; outcome writes serialize the versioned
  payload and reject caller/verifier outcome conflicts before idempotency can
  short-circuit. Outcome reads expose the payload for audit/replay, and unknown
  persisted outcome values fail closed. Migration and DB-backed proof remain
  pending while execution is restricted.
- The MCP bus now exposes `submit_verification_result`. It decodes a versioned
  verifier payload, derives rather than accepts the outcome value, forwards
  deterministic evidence to the repository, and reuses the existing reversible
  learning recomputation path only after every cited artifact resolves through
  a host-supplied lossless resolver; without one it fails closed. Legacy human
  feedback remains unchanged. Persisted evidence-bundle resolution, bus
  wiring, migration, and outcome replay still require runtime verification.
- Regression-loop bridge is implemented but runtime-unverified. Migration
  `022` adds the neutral `rejected_hypothesis_id` outcome link; it remains
  distinct from accepted-hypothesis authority. A rejected deterministic
  verifier result resolves only the tenant-scoped persisted hypothesis payload,
  constructs a review candidate from its claim, mechanism, cited evidence, and
  unambiguous path/symbol target, then atomically links the candidate to the
  newly persisted outcome.
- Repository and database fixtures prove the candidate is pending, idempotent
  replay yields one linked candidate, and no active constraint is created. The
  feedback module passes the same rejected-hypothesis identifier through the
  verified-outcome path. Live migration/MCP-bus proof remains pending; this
  evidence must not be treated as a completed end-to-end regression replay.
- Codex-assisted brief review is now a separate, runtime-unverified advisory
  lane. `BriefReview` records four bounded quality dimensions, stable evidence
  citations, findings, and a qualitative verdict. Migration `021` and
  `submit_brief_review` persist that record idempotently only after cited IDs
  resolve against the brief's persisted evidence bundle. Reviews do not create
  outcomes, invoke learning, accept/reject changes, or activate constraints.
  Database migration and MCP runtime proof remain pending.
- No terminal, database, migration, service, Docker, or pytest process was
  launched because the environment remains restricted. All tests in these
  slices are pending runtime verification; no green claim is implied.

### 2026-09-08: Accepted-Outcome Learning Replay (Partially Runtime-Proven)

- Migration `028` adds `cortex_learning_replay_events`, an append-only,
  outcome-keyed projection. A `ready` event carries the exact decision-log ID
  and policy version, frozen learning-policy snapshot, lossless verifier
  payload, and memory-ranking inputs. Missing or ambiguous decision history is
  stored as `unavailable` with an explicit reason and cannot affect learning.
- Both durable outcome write paths capture an accepted verifier result and its
  replay inputs in the same transaction. The outcome repository now requires a
  lossless artifact resolver for every verifier payload, so direct repository
  writes can no longer bypass the MCP boundary's source-artifact validation.
- `BriefLearningService` now recomputes only from `ready` replay events. It
  validates the stored `VerificationResult` and reconstructs the event's frozen
  `LearningPolicy`; human feedback, rejected outcomes, ignored outcomes, and
  unverified rows cannot alter memory feedback scores.
- `LearningReplayRepository.backfill` now reconstructs missing event rows from
  pre-028 accepted outcomes using only their stored verification payload and
  persisted brief inputs. A malformed historical projection is recorded as an
  explicit unavailable event, never treated as empty ready learning data.
- An idempotent retry of an accepted verified outcome also reconciles a missing
  replay event from that same stored payload. It cannot substitute retry-time
  evidence, and replay-event outcome uniqueness makes the repair idempotent.
- `backfill_learning_replay` is a tenant-scoped feedback-module operator tool:
  it rebuilds only missing replay events from durable outcomes, then recomputes
  learning. If rebuilding fails, recomputation is skipped and the connection is
  closed; no partial replay is treated as learning evidence.
- The direct module test enforces strict-tenant rejection before it opens a
  connection. The older top-level-server tenant registry does not enumerate
  module-registered tools and is recorded as a separate registry-refactor debt;
  it is not used as evidence that this tool is classified.
- `get_verification_lifecycle` now exposes the stored append-only lifecycle
  chain for a brief as an ordered, read-only MCP payload. It returns only
  durable event states and an optional stored verifier payload; malformed brief
  IDs fail before opening a database connection.
- Dynamic constraints now require nonblank `reason`, `source_kind`, and
  `source_ref` at the repository boundary before deduplication or database
  access. This prevents a retry from bypassing audit provenance and keeps every
  future hard-layer injection attributable to a human or durable source.
- Existing candidate promotion already supplies candidate provenance; direct
  repository fixtures now provide explicit operator provenance. The live
  database migration path remains unproven until `CHIPS_TEST_DB_URL` is
  available.
- An idempotent retry of a rejected verified outcome now returns only the
  stored rejected-hypothesis and linked-candidate identities. The linked
  candidate remains discoverable after human review because retrieval is
  source-outcome-based, status-independent, and deterministic; retries never
  enqueue another candidate or trust retry-supplied rejection provenance.
- The legacy decision-log `Verifier` is now documented accurately as a
  deterministic, shadow-only durability labeler. It derives `good`/`bad`/
  `unknown` only from persisted edited files and adverse-event history. It is
  not a `VerificationResult`, has no reward/enforcement consumer, and remains
  runtime-unproven for database-backed execution on this workstation.
- Harvester health now exposes replayability separately from recoverability:
  no raw truth is `unavailable`, a retained raw history is `available` only
  with an operator-approved range, an owned replay is `in_progress`, and a
  blocked run is `manual_only`. This is a pure, read-only projection; live MCP
  and database proof remains pending.
- The required manual resume/reset action is implemented as a non-destructive
  blocked-run resume: an operator supplies the complete immutable replay range,
  the status repository acquires a new fenced replay lease only from `blocked`,
  and the controller records a fresh checkpoint. No reset-to-idle operation is
  added because it would erase recovery evidence and weaken raw-truth safety.
- Focused local verification covers the replay policy, repository, learning
  service, outcome repository, and feedback module (`66 passed`). The later
  compiled-brief regression fixture is present but remains runtime-unproven on
  this machine because database tests skip without `CHIPS_TEST_DB_URL`. The
  FastMCP bus now imports and constructs all registered modules in this
  interpreter; database-backed tool execution remains separately unproven.
- Focused unit and modular MCP tests pass (`58 passed`). Migration and
  database-backed replay tests are present but explicitly skipped without a
  configured database. The server-level MCP construction path is now proven in
  this workstation interpreter; actual database-backed tool calls remain
  runtime-unverified because no backend is configured. No Docker or service was
  started.
- The incident regression fixture now captures its rejected verifier source in
  the immutable external-artifact registry, promotes the candidate only through
  human review, compiles a later matching brief with the learned constraint,
  proves an unrelated scope is clean, persists the later hard layer, exposes
  `con:<uuid>` in its evidence bundle, and proves supersession removes the old
  warning. It is collected but skipped without `CHIPS_TEST_DB_URL`; this is a
  stronger fixture contract, not live replay proof.
- Human-confirmed constraint retirement now uses one tenant-scoped CTE: it
  locks a pending retire suggestion, retires only its linked active constraint,
  then marks the suggestion retired only when that constraint transition
  succeeds. This removes the prior non-atomic, unscoped constraint update;
  focused repository and tool tests prove the query contract, while database
  execution remains runtime-unverified.
- The active interpreter now constructs the complete `chips-cortex` FastMCP bus
  and registers all 14 modules. List-returning memory and Git tools opt out of
  FastMCP structured-output schema generation because this installed
  FastMCP/Pydantic pair cannot model a top-level list root; their JSON payloads
  remain available as unstructured tool output. A full no-container suite now
  passes (`1386 passed, 181 skipped`); skipped tests are database-backed paths
  without `CHIPS_TEST_DB_URL`, not passing live-proof evidence.
- Program 2 remains incomplete: live migration proof, end-to-end MCP bus proof
  in the locked dependency environment, execution of the replay-event backfill
  against real historical rows, and an incident-level regression replay still
  require verification.

### 2026-09-08: Static Contract And Test-Harness Follow-Up (Incomplete)

- `pyrefly.toml` now pins `C:/Python313/python.exe`, so a plain Pyrefly run
  uses the project interpreter rather than a PATH-selected Python 3.11
  environment. This made the static-analysis backlog reproducible: `102`
  diagnostics before the first repairs and `71` after the slices below. It is
  not yet a clean project-wide type gate.
- The telemetry span boundary now exposes a structural `SpanWriter` contract
  instead of `object`, and the recovery lease-fence helper is explicitly
  `NoReturn`. Focused tracing and recovery tests pass; Pyrefly no longer
  reports builder `set_attribute` or recovery unbound-state diagnostics.
- Optional OpenTelemetry and Prometheus bindings narrow only after their
  existing runtime availability gates. Direct Pyrefly checking of both
  observability modules is clean, while unavailable dependencies still leave
  telemetry and metrics safely disabled at runtime.
- Compiler retrieval now depends on a separate `HarvesterReadStore` capability
  rather than the full ingestion/rebuild store. The read-only test double is
  runtime-checked and cannot silently claim write methods; `HarvesterStore`
  remains the larger ingestion protocol. This is the pre-trigger store seam
  for a future Dolt decision, not a versioned-store implementation.
- Review-queue prioritization now preserves the concrete row type through its
  generic helper instead of erasing it to `object`. Retirement-suggestion
  ordering and the MCP wire payload are unchanged; focused queue/tool tests and
  scoped Pyrefly checks are green.
- The immutable external-artifact registry now accepts the concrete Psycopg
  connection used by feedback. Unscoped feedback can still resolve evidence
  persisted with its brief, but external artifacts remain unavailable without
  tenant context and therefore fail source validation closed. Tenant-scoped
  external hash validation is unchanged. Temporary-database DDL now composes
  database identifiers through Psycopg SQL objects rather than interpolation.
- The first tenant-scoped dynamic-SQL cohort (persisted evidence bundles and
  brief hypotheses) now uses Psycopg composable query fragments with all
  values bound as parameters. This establishes a tested migration pattern;
  broader write-repository and outcome-query conversion remains pending rather
  than being hidden behind casts or ignored diagnostics.
- Static remediation is now reproducible at `28` Pyrefly diagnostics, down
  from `102` after the configured Python 3.13 baseline. The no-container suite
  remains green at `1391 passed, 181 skipped, 2 warnings`; skipped
  database-backed paths still do not constitute live completion evidence.
- A repeated Hypothesis `too_slow` failure was isolated to a finite four-ID
  strategy whose reported seeds passed alone. The property retains its original
  domain and assertion but locally suppresses only that host-scheduling health
  check; it does not use a seed, reduce the input space, or change global
  Hypothesis behavior. The subsequent no-container full suite is green:
  `1388 passed, 181 skipped, 2 warnings`.
- Live database, daemon, migration, and database-backed MCP paths remain
  runtime-unverified without `CHIPS_TEST_DB_URL`; no static repair is counted
  as proof of those completion gates.

### 2026-09-08: Capability And SQL Boundary Follow-Up (Incomplete)

- The test-context MCP tool now depends on the runtime-checkable
  `HarvesterTestContextStore` capability rather than the full ingestion and
  rebuild protocol. Its injected test double proves it has only the two
  required read methods; the tool now narrows through `isinstance` rather than
  `hasattr`. Focused tests pass (`28 passed`) and the scoped Pyrefly check is
  clean. This strengthens the pre-trigger storage boundary without adding a
  versioned store or changing query behavior.
- `ConstraintCandidateRepository.get`, `.list`, and `.review` now construct
  tenant-scoped predicates from static Psycopg composable fragments, with all
  values bound in the existing `build_tenant_scope` order. Unit mocks prove
  each path passes a `sql.Composed` query and preserves its tenant parameters;
  focused tests pass (`7 passed`) and the scoped Pyrefly check is clean.
- The reproducible full Pyrefly backlog is now `23` diagnostics. Nineteen are
  remaining code paths with dynamic SQL or a harvester-store narrowing issue;
  four are dependency-derived `duckdb`/`flashrank` diagnostics in the configured
  interpreter. The missing packages are retained as environment evidence, not
  silenced with static-analysis ignores.
- No database-backed claim changes: the environment still lacks
  `CHIPS_TEST_DB_URL`, so migration, replay, live MCP, and incident-regression
  proof remain incomplete.

### 2026-09-08: Further Static Boundary Remediation (Incomplete)

- The append-only decision-log read/update paths (`get`, `for_brief`, and
  `set_verifier_outcome`) now use static Psycopg composable SQL. The focused
  mock contract proves tenant parameter ordering, preserved oldest-first brief
  ordering, and unchanged JSONB outcome binding (`3 passed`).
- `GitIngestion` now accepts only a complete runtime-checkable
  `HarvesterStore`; all other constructor inputs are adapted as Psycopg
  connections. The red test revealed a concrete prior misclassification: a
  valid injected store which also exposed `execute` was wrapped as a database
  adapter. The new test proves complete stores retain identity and
  execute-only inputs are adapted (`12 passed`).
- The reproducible full Pyrefly backlog is now `19` diagnostics: fifteen
  remaining code paths and four dependency-derived `duckdb`/`flashrank`
  diagnostics. This is static progress only; it does not change the outstanding
  live database and end-to-end completion gates.
- The non-container full suite passes after these boundary changes (`1399
  passed, 181 skipped, 2 warnings`). The skipped database-backed tests remain
  unproven because `CHIPS_TEST_DB_URL` is unavailable; the cache-permission and
  multipart deprecation warnings are environmental/dependency warnings.

### 2026-09-08: Agent-Facing Query Hardening (Incomplete)

- The MCP diffs tool's commit and co-change queries now use static Psycopg
  composable SQL. Scope, tenant, and limit values remain bound; an empty scope
  still omits the commit `WHERE` clause and co-change queries retain their
  fixed bound (`24 focused tests passed`).
- Active-constraint `retire` and `for_scope` queries now use composable SQL
  without changing the wildcard-or-exact scope rule, active-only filtering,
  recent-first ordering, or soft-retirement behavior (`10 focused tests
  passed`).
- The reproducible full Pyrefly backlog is now `15` diagnostics: eleven
  remaining code paths and four dependency-derived optional-package diagnostics. The
  live database, replay, MCP, and incident-regression completion gates remain
  outstanding.

### 2026-09-08: Retrieval Store SQL Hardening (Incomplete)

- Memory retrieval (`get`, `list_by_scope`, and `semantic_search`) now uses
  static composable Psycopg SQL. The test contract preserves tenant parameter
  ordering, exact scope matching, archive exclusion, vector `<=>` ranking, and
  result limits (`21 focused tests passed`).
- The reproducible full Pyrefly backlog is now `12` diagnostics: eight remaining
  code paths and four dependency-derived `duckdb`/`flashrank` diagnostics. Live
  migration, database-backed replay, MCP execution, verifier-learning, and
  incident-regression proof are still not complete.

### 2026-09-08: Constraint Lifecycle CTE Hardening (Incomplete)

- All retirement-suggestion query paths now use static composable SQL. The
  atomic CTE remains a single execute/commit path and is test-pinned for the
  pending-suggestion lock, tenant-matched active constraint transition, and
  final suggestion-to-retired-constraint identity check (`8 focused tests
  passed`).
- The reproducible full Pyrefly backlog is now `8` diagnostics: four remaining
  code paths and four dependency-derived diagnostics from unavailable DuckDB
  and FlashRank packages. Live database, replay, verifier-learning, MCP, and
  incident-regression completion gates remain outstanding.

### 2026-09-08: Learning Replay Read Hardening (Incomplete)

- The learning replay reader now uses composable SQL while remaining strictly
  limited to immutable `ready` verifier events. Its test pins the replay source,
  ready status, and tenant binding (`5 focused tests passed`), so this static
  change cannot expand learning eligibility.
- The reproducible full Pyrefly backlog is now `7` diagnostics: three remaining
  code paths and four dependency-derived diagnostics from unavailable DuckDB
  and FlashRank packages. The live runtime completion gates remain unchanged.

### 2026-09-08: Outcome Lifecycle Read Hardening (Incomplete)

- `BriefOutcomeRepository.get_for_brief` now builds its tenant-scoped predicate
  from static Psycopg composable fragments. The focused contract preserves every
  persisted outcome-authority field, bound `(brief_id, tenant_id)` ordering, and
  deterministic `created_at ASC, id ASC` replay order (`37 focused tests passed`).
- The reproducible full Pyrefly backlog is now `6` diagnostics: two remaining
  code paths and four dependency-derived diagnostics from unavailable DuckDB and
  FlashRank packages. This static change does not prove database-backed outcome
  replay, verifier learning, or regression prevention at runtime.

### 2026-09-08: Adverse-Event Verifier Read Hardening (Incomplete)

- `adverse_events_for_files` now composes its durable commit/defect-corpus query
  from static Psycopg fragments. The executable non-DB unit contract proves a
  composed tenant query with the original `(after, before, files, tenant_id)`
  binding order (`1 focused test passed`); the database-backed behavioral suite
  remains skipped without a configured test database.
- The reproducible full Pyrefly backlog is now `5` diagnostics: one remaining
  code path and four dependency-derived diagnostics from unavailable DuckDB and
  FlashRank packages. Runtime verifier labeling and database-backed regression
  proof remain unverified.

### 2026-09-08: Unlabeled Verifier Reader Hardening (Incomplete)

- `Verifier._unlabeled` now uses static Psycopg composable SQL while preserving
  shadow-only `verifier_outcome IS NULL` eligibility, optional tenant binding,
  complete decision-log row decoding, and oldest-first ordering. Its executable
  mock contract proves both the composed query and row preservation (`1 focused
  test passed`).
- Full Pyrefly now reports only `4` dependency-derived diagnostics: unavailable
  DuckDB (`missing-import` plus consequent `NoneType.connect`) and FlashRank
  imports in the configured interpreter. No dynamic-SQL code diagnostics remain.
  This is not production readiness: DB-backed lifecycle/replay/verifier proof,
  live MCP execution, and dependency-environment verification remain outstanding.

### 2026-09-08: Static Hardening Suite Verification (Incomplete)

- The non-service full suite is green after the SQL-boundary remediation:
  `1406 passed, 181 skipped, 2 warnings`. The additional focused contracts are
  executable outside database-gated modules; no database, daemon, or MCP server
  was started.
- The skipped tests still represent unmet runtime proof, not passing evidence.
  The known warnings are the unavailable `.pytest_cache` write path and the
  third-party `python_multipart` deprecation warning.

### 2026-09-08: Lint And Test-Harness Quality Closure (Incomplete)

- First-party production and test sources now pass the complete Ruff gate with
  no suppressions (`ruff check src tests`). Cleanup was split into isolated,
  test-guarded slices; no broad auto-fix or formatting sweep was used.
- The non-service suite remains green after that cleanup: `1406 passed, 181
  skipped, 2 warnings`. The DuckDB test still skips when the optional package
  is absent, and its import order now preserves that behavior while remaining
  lint-clean.
- This quality gate does not erase the runtime boundary: the configured
  interpreter still lacks DuckDB and FlashRank for full Pyrefly/import-path
  verification, and no DB-backed lifecycle, replay, live MCP, or regression
  prevention test has run without an explicit database endpoint.

### 2026-09-08: Optional Dependency Degradation Contract (Incomplete)

- New no-package characterization tests prove that an unavailable FlashRank
  reranker preserves the original retrieval objects and emits an explicit
  `unavailable` metric, while an unavailable DuckDB exporter raises its clear
  error before attempting any connection (`2 focused tests passed`).
- These tests prove safe degradation in this interpreter. They do not prove the
  DuckDB export or FlashRank cross-encoder paths themselves; those still require
  the declared dependencies to be installed and verified rather than type-check
  suppressions.

### 2026-09-08: Local Quality Snapshot (Incomplete)

- The current local non-service verification baseline is `1408 passed, 181
  skipped, 2 warnings`; `ruff check src tests` is clean. The two warnings are
  the denied pytest-cache write and third-party multipart deprecation.
- Production readiness is still unproven. The absent `CHIPS_TEST_DB_URL` and
  `CHIPS_DB_URL` leave the database-backed migration, replay, verifier
  lifecycle, MCP execution, and end-to-end regression-prevention gates
  unavailable. DuckDB and FlashRank also remain absent from this interpreter,
  leaving their positive paths and four Pyrefly dependency diagnostics pending.

### 2026-09-09: DuckDB And FlashRank Local Environment (Incomplete)

- A project-local `.venv-local` was synchronized from the locked dependency set
  after the existing `.venv` could not be used due to its inaccessible `lib64`
  link. It imports `duckdb==1.5.3` and FlashRank successfully without changing
  the shared Python installation.
- Positive DuckDB export and optional-dependency boundary tests pass in that
  environment (`4 passed`). The exporter now fails with its public
  `RuntimeError` if the availability flag and imported module disagree, rather
  than raising an internal `AttributeError`.
- Pyrefly reports `0 errors` when explicitly pointed at `.venv-local`. The
  repository configuration deliberately still targets the portable configured
  interpreter, so it must not be changed to hard-code this machine-local path.
- FlashRank's installed cross-encoder/model-download path is not claimed
  verified: invoking it would fetch a model and was intentionally not run under
  the current restricted runtime. Its safe-unavailable behavior remains
  covered; a network-enabled, controlled integration run is still required.

### 2026-09-09: FlashRank Positive Rerank Verification (Complete Locally)

- CHIPS initialized its configured `ms-marco-MiniLM-L-12-v2` FlashRank model
  in `.flashrank_cache` through the production `_get_ranker` path.
- A real public `rerank` call ranked a bearer-token authentication passage above
  an initially higher-scored, unrelated CSS passage. The resulting signals
  included the expected normalized `rerank_score` values (`1.0` and `0.0`).
- This proves the local cached-model path and score merge. It does not yet prove
  cold-start download behavior, model-cache retention, or production latency
  under concurrent requests.

### 2026-09-10: Replay And Verifier Outcome Integrity (Implemented, Runtime-Unproven)

- Replay compilation now binds pre-fix evidence to a task and repository revision,
  rejects changed worktree paths including staged and untracked edits, and exposes
  an isolated counterbalanced-session boundary. The boundary verifies distinct
  session and evidence-store attestations but does not claim that an external
  runner or database is isolated until a concrete session factory proves it.
- Durable verification lifecycle replay now fails closed for malformed persisted
  event chains: indices must be contiguous from one, the chain must begin
  `submitted -> verifying`, and it must end in exactly one terminal result.
  Idempotency keys now bind immutable outcome semantics (outcome, note,
  hypothesis authority, and resolved constraints); a conflicting retry cannot
  mutate `agent_edited_files` before it is rejected.
- Manual feedback remains non-learning input. Only a submitted deterministic
  verification result can invoke the learning recomputation path. Focused proof:
  `114 passed`; Pyrefly with `.venv-local` reports `0 errors`.
- Runtime proof remains incomplete: no configured database endpoint exists for
  migration-backed lifecycle tests, no concrete isolated session factory has
  exercised an external verifier, and the existing runtime verifier remains a
  shadow durability labeler rather than an adapter-execution orchestrator.

### 2026-09-10: Harvester Recovery Fail-Closed Hardening (Implemented, Runtime-Unproven)

- A failed harvester record without `last_failed_at` now blocks for operator
  repair instead of replaying without backoff evidence. A valid replay requires
  a timestamped failure state and remains bounded by the existing policy.
- Replay checkpoint and durable replay-status success now finalize in one
  transaction. A finalization error or lost lease rolls back both updates; the
  controller never attempts to downgrade an immutable terminal checkpoint or
  fence a newer owner.
  Checkpoint-store failure does not prevent the separate status writer from
  blocking the run.
- The recovery decision/controller unit suite passes (`32 passed`), Ruff and
  Serena diagnostics are clean. Live daemon, database, and checkpoint-store
  fault injection remain unverified without a configured test database.

### 2026-09-12: Verifier Evidence And Promotion Hardening (Partially Proven)

- `capture_and_assemble_verification_result` now constructs and validates the
  canonical deterministic result before it writes any append-only verification
  artifacts. Invalid observations, including duplicate check IDs, therefore
  fail before they can leave orphaned evidence that no valid outcome can cite.
- An adversarial review also found and closed a citation-purity hole: every
  artifact ID cited by the returned result must now be captured from an
  observation in the same call. A mismatched observation fails before any
  append-only write, preventing a result from citing unresolved evidence.
- Candidate promotion now requires an active promoted constraint with the same
  tenant as the candidate at the persistence boundary. This protects direct or
  internal repository callers in addition to the existing MCP-level tenant
  lookup and lock.
- A new isolated `VerificationExecutionPlan` orchestrator executes only
  explicitly declared test commands, combines them with externally observed
  lossless rule/finding/trace evidence, rejects duplicate check IDs before any
  command runs, then delegates persistence to the verified capture boundary.
  Plan inputs are canonicalized and frozen so caller mutation cannot alter an
  authorized run after preflight; malformed command entries are rejected at
  construction rather than failing later during execution. Command-bearing
  plans also require an explicitly injected runner, preventing accidental
  promotion into a default command-execution surface. MCP/outcome wiring is
  deliberately deferred until this isolated execution contract has live
  persistence proof.
- The focused test adapter now converts an operating-system launch failure
  (for example, a missing executable) into a lossless `unavailable` check with
  the original diagnostic, rather than raising and losing verifier outcome
  closure. Output decoding failures receive the same treatment; timeout remains
  separately represented by `timed_out`. Other exceptions still surface as
  defects. An attempted unavailable source correctly yields an `inconclusive`
  result; only an empty source set yields `verification_unavailable`.
- Focused system-Python verification passed: verifier execution (`5 passed`),
  candidate repository (`11 passed`), verifier contract and test-adapter suite
  (`38 passed` including the orchestrator), and pure regression-constraint
  fixtures (`17 passed`). The post-slice full non-container suite passed
  (`1722 passed, 177 skipped`).
- These results do not satisfy the live completion gate. No `CHIPS_TEST_DB_URL`
  or `CHIPS_DB_URL` is configured, so migration-backed outcome lifecycle,
  candidate promotion, MCP-bus submission, and incident/regression replay
  remain runtime-unverified. The project `.venv` is also incomplete (no Python
  interpreter); focused tests currently use `C:/Python313/python.exe`.
- The existing feedback/outcome/MCP contract surface passed `96` focused tests:
  submission decodes the versioned verifier payload, resolves lossless brief
  and tenant-scoped external artifacts, validates citations before persistence,
  records the durable outcome, and invokes reversible learning only afterward.
  This is contract proof, not a substitute for migration-backed live proof.
- The first live proof command is deliberately narrow and already has a
  database-backed fixture: with both `CHIPS_TEST_DB_URL` and `CHIPS_DB_URL`
  pointed at a disposable migrated database, run
  `C:/Python313/python.exe -m pytest tests/db/test_test_execution_artifact_flow.py -q`.
  It proves the full test-observation -> immutable artifact -> verified outcome
  -> append-only lifecycle chain before broader MCP and incident-replay tests.

### 2026-09-10: Verification Payload Canonicalization (Implemented)

- `VerificationResult.from_checks` now orders checks by stable `check_id`.
  Equivalent deterministic check sets therefore produce byte-equivalent
  verification payloads and failure signatures regardless of observation
  arrival order. Payload deserialization uses the same canonical constructor,
  and direct noncanonical construction fails closed. `VerificationCheck` also
  canonicalizes its unique lossless artifact IDs before they enter a payload or
  signature.
- Focused verifier, outcome, and replay tests pass (`98 passed`); Ruff and
  Serena diagnostics are clean. This is a deterministic contract guarantee,
  not evidence that an external verifier has executed in this environment.

### 2026-09-10: Offline Verification Baseline Reconciled (Incomplete)

- The complete non-service suite now passes locally: `1494 passed, 182 skipped`.
  The skipped tests are database-backed or runtime/service integration coverage;
  they remain unavailable because neither `CHIPS_DB_URL` nor
  `CHIPS_TEST_DB_URL` is configured in this environment.
- First-party linting passes with Ruff. Local Pyrefly reports `0 errors`; its
  existing `PYTHONPATH` warning and configured suppressions are not treated as
  proof of an external dependency environment.
- This baseline incorporates compatibility updates to stale unit doubles for
  the current build-and-log and harvester-store protocols. It does not close
  the lifecycle, verifier, learning, or regression-prevention runtime gates.

### 2026-09-10: Verifier Input And Signature Hardening (Implemented, Runtime-Unproven)

- `VerificationCheck` now requires an immutable tuple of artifact IDs, so a
  malformed string or mutable list cannot become a differently interpreted
  provenance sequence. Verifier adapters reject non-integer exit codes and
  non-boolean observed states rather than coercing them into pass/fail output.
- Failure signatures now include the failed check kind. New payloads emit
  schema version `3`; readers validate v2 signatures with the legacy algorithm
  and normalize accepted v2 payloads into the current canonical result. V1
  payloads remain readable.
- The durability shadow verifier returns explicit unknown labels for malformed
  persisted edited-file data or timestamps rather than allowing a mature-window
  `good` label from character-split, invalid paths, or malformed time values.
  The verifier remains a shadow-only labeler and is not an external execution
  proof.
- Focused verifier/outcome tests pass (`131 passed`); the complete offline
  suite passes (`1494 passed, 182 skipped`). Database-backed lifecycle and
  adapter-execution proof remain unavailable without a configured database and
  concrete verifier runner.

### 2026-09-10: Runtime Proof Handoff (Prepared, Not Executed)

- `08_09_runtime_proof_runbook.md` defines the explicit database preflight,
  migration, lifecycle/replay, verifier/regression, and adapter-execution
  evidence required to close the remaining runtime gates. It never starts a
  container or selects an implicit database endpoint.
- No runtime command was executed in this environment because
  `CHIPS_DB_URL` and `CHIPS_TEST_DB_URL` are unset. The runbook is a
  reproducible handoff, not runtime proof or a production-gating promotion.

### 2026-09-12: Disposable PostgreSQL Runtime Proof (Partially Closed)

- A disposable local `pgvector/pgvector:pg16` PostgreSQL instance was migrated
  through revision `031` and used only for runtime proof. This validates the
  repository and migration paths against the extension required by the schema;
  a plain PostgreSQL image was rejected because it cannot create the `vector`
  extension.
- The explicit test-observation -> immutable artifact -> verified outcome
  lifecycle proof passed (`1 passed`). Expanded database-backed verifier,
  outcome, learning, and constraint-candidate persistence passed (`31 passed`),
  including promotion's active same-tenant constraint requirement. Harvester
  status/replay persistence passed (`10 passed`) and constraint
  supersession/retire-suggestion persistence passed (`3 passed`).
- The initial DB-enabled full suite exposed one invalid test fixture, not a
  production entropy defect. The fixture expected positive entropy from two
  one-off co-change pairs, while the locked signal definition deliberately
  excludes pairs below support `2`. The historical rebuild proof now provides
  two supported partners and passes both in isolation and in the full
  ingestion suite (`13 passed`), preserving the threshold and the intended
  rebuild assertion.
- Final DB-enabled full-suite evidence: `1895 passed, 6 skipped, 1 warning`
  in `206.70s`. The six skips are explicit environment capabilities, not
  silently disabled assertions: full OpenTelemetry packages, DuckDB,
  `CHIPS_RUNTIME_DB_URL` snapshot-runtime proof, configured E5 runtime
  endpoint/model/version/dimensions, and `CHIPS_REQUIRE_OTEL` local policy.
  The `python_multipart` pending-deprecation warning remains external-library
  noise. This is strong database-backed lifecycle proof, but not proof of
  those omitted integrations.
- The local project `.venv` remains incomplete, so this run deliberately used
  `C:/Python313/python.exe`. Dependency-environment repair and configured
  OTel/DuckDB/E5/runtime-snapshot integration proof remain open operational
  items; none is promoted by this result.

### 2026-09-12: Harvester Provider-Interruption Recovery Proof (Partially Closed)

- Added a database-backed daemon boundary test for the failure mode that unit
  doubles did not prove: a provider failure after ingestion begins. It injects
  an `OSError` from the embedding provider against a fresh migrated pgvector
  database and asserts that the transaction rolls back both raw commit truth
  and memory projection, while the independently committed lifecycle record
  becomes `failed` with no active lease and an actionable error.
- The identical commit is then retried through the same daemon boundary. The
  test proves exactly one raw commit and one memory are persisted and the
  lifecycle converges to `succeeded` with failure count reset. This is a
  bounded provider-interruption/retry proof, not a claim that an E5 endpoint
  is available.
- Verification: the new integration test passed (`1 passed`) on a fresh
  database migrated through revision `031`; the related status, checkpoint,
  daemon integration, and daemon unit suites passed (`39 passed`). The
  configured real-E5 runtime test remains an explicit skipped capability until
  its endpoint, model, version, and dimensions are supplied.

### 2026-09-12: Context Brief Snapshot Runtime Proof (Closed)

- The opt-in PostgreSQL snapshot proof ran on a fresh disposable pgvector
  database migrated through revision `031`, with `CHIPS_RUNTIME_DB_URL`
  explicitly configured. It persisted a complete `ContextBrief` through
  `BriefBuilder._persist`, resolved it through the fail-closed
  `BriefSnapshotRepository`, and asserted exact round-trip equality.
- Verification: `tests/compiler/test_context_brief_snapshot_runtime.py`
  passed (`1 passed`). This closes the lossless brief-snapshot persistence
  boundary, including tenant identity, evidence bundle, constraints, retrieved
  material, compression trace, and edit policy. It does not prove an external
  verifier, telemetry source, or embedding endpoint.

### 2026-09-12: MCP Feedback Outcome Closure Proof (Closed)

- Added a database-backed public-boundary test for
  `FeedbackModule.submit_verification_result`. The test creates a tenant-bound
  brief and immutable verification artifact, submits a canonical passing
  `VerificationResult` through the MCP module's real connection factory, and
  verifies the acknowledged outcome against persisted rows.
- The append-only lifecycle is pinned as `submitted -> verifying -> accepted`.
  The two pre-completion events intentionally contain no artifact IDs because
  no completed deterministic result exists yet; the terminal event carries the
  canonical lossless artifact ID. This prevents a later implementation from
  either omitting lifecycle transitions or assigning invented evidence to an
  earlier state.
- Verification: the new public-boundary proof plus the related outcome and
  lifecycle repository database suites passed (`20 passed`). This closes the
  MCP-to-durable-outcome path for existing test artifacts; external rule and
  trace adapters remain unavailable until their actual sources are configured.
- The same public submission was then replayed with its identical idempotency
  key and canonical payload on a fresh migrated database. It returned the
  original outcome ID with `deduplicated=true` and left exactly one outcome row
  and one three-event lifecycle (`1 passed`). A PostgreSQL startup readiness
  race was retried only after initialization completed; it was not treated as
  product-test evidence.

### 2026-09-12: Forward-Pilot Measurement Integrity (Partially Closed)

- Forward comparative evaluation now enforces arm isolation: baseline agent
  requests cannot receive a persisted CHIPS brief, while every CHIPS arm must
  receive the exact persisted brief selected for the pilot. A run is accepted
  only when the agent execution completed and the deterministic verification
  evidence satisfies the task contract.
- Missing tool telemetry remains `null`, not a fabricated zero. This prevents
  an unavailable event stream from appearing as a CHIPS efficiency gain in the
  counterbalanced comparison.
- The immutable pilot manifest now records canonical, sanitized replay
  metadata: dependency-lock identity, model and harness configuration, sorted
  tool permissions, environment identity, and explicit budget. The type accepts
  no raw environment mapping: callers provide an environment identity only and
  remain responsible for passing sanitized model/harness values. The metadata
  object rejects blank, duplicate, mutable, or invalid budget inputs before
  persistence.
- Verification: forward-execution, runner, replay, and artifact-manifest
  suites passed (`101 passed`). This establishes fair and reproducible
  measurement mechanics only. It is not a product-usefulness claim: the first
  paired live coding-agent experiment is still blocked on a functioning outbound
  agent runtime and must be run against a new feature or bug task, not
  historical reconstruction.

### 2026-09-12: Public Terminal-Outcome Distinction (Closed)

- A disposable pgvector PostgreSQL instance migrated through revision `031`
  exercised `FeedbackModule.submit_verification_result` for every deterministic
  terminal state: `accepted`, `rejected`, `inconclusive`, and
  `verification_unavailable`.
- Rejected verification requires a persisted rejected hypothesis and produces a
  linked pending `ConstraintCandidate`; it cannot become an orphan failure or
  active constraint. Inconclusive verification retains a lossless captured
  unavailable observation. Verification-unavailable is represented by an empty
  deterministic check set and carries no invented source artifact.
- Each result persists the lossless payload and the same append-only lifecycle
  shape, `submitted -> verifying -> terminal`. Verification: the public
  feedback database module plus the forward-evaluation focused suites passed
  (`105 passed`). This proves durable terminal-state separation, not external
  rule or trace adapter availability.

### 2026-09-12: Projection-Rebuild Health And Recovery Proof (Closed)

- `python -m chips.ops.rebuild_harvester_projections` is now the explicit
  operator path for rebuilding derived corpus and signal projections from raw
  commit truth. It uses the existing fenced harvester status row rather than a
  second lifecycle store.
- The rebuild remains atomic: `GitIngestion` rolls back derived projection
  changes before the controller records a durable failed status. Health then
  identifies the failure signature and exposes
  `rebuild_derived_projections` as the recoverable manual action. A lost status
  ownership completion fails closed rather than reporting an unproven success.
- Verification: a fresh disposable pgvector PostgreSQL instance migrated
  through revision `031` proved operation success and injected projection
  failure-to-health visibility. The combined projection-rebuild and public
  feedback database modules passed (`6 passed`). This does not prove a real
  embedding provider, because projection rebuild reads existing raw truth only.

### 2026-09-12: Shadow Decision-Label Immutability (Closed)

- Shadow durability labels on `cortex_decision_log` are now compare-and-set:
  `set_verifier_outcome` writes only when the row has no existing verifier
  outcome. A later run, including one with a conflicting result, returns no
  update and cannot mutate historical shadow evidence.
- Verification: a fresh disposable pgvector PostgreSQL instance migrated
  through revision `031` created a live brief decision, persisted a first
  shadow label, attempted a conflicting second label, and retained the original
  payload (`6 passed`). The change preserves replayability and makes no reward,
  enforcement, or production-gating decision.

### 2026-09-12: Shadow-Gate Error-Rate Semantics (Implemented, Unpopulated)

- `shadow_gate_metrics` defines the deterministic confusion-matrix contract for
  shadow labels. A `bad` label is the positive class; only unanimous human
  reference labels are counted. Unknown verifier labels and contested human
  adjudications are excluded and reported, never averaged into a favorable
  rate.
- Existing `BriefReview` rows are intentionally not reused as reference truth:
  they assess brief quality, not whether a later durability label was correct.
  A dedicated durable human-adjudication path and actual reviewed decisions are
  still required to measure false-positive/negative rates. Verification:
  focused metric, shadow-verifier, and decision-log tests passed (`15 passed`).

### 2026-09-12: Shadow-Gate Review Evidence Integrity (Closed)

- Migration `032` adds tenant-scoped, append-only human shadow-gate reviews.
  Each review must name an already-labeled decision and one or more immutable
  verification-artifact IDs belonging to the same tenant. Unresolved evidence
  fails closed before the review is persisted; arbitrary explanatory strings
  cannot become audit evidence. The artifact registry does not yet encode a
  machine-verifiable causal link from a review artifact to that decision; that
  relevance remains the reviewer's explicit attestation and is not sufficient
  for production-gate promotion.
- The review-derived error metrics remain deliberately unpopulated until real
  operators supply unanimous adjudications. This persistence proof establishes
  evidence integrity and replayability, not a promotion threshold or a
  production-gating claim.
- Verification: a fresh disposable pgvector PostgreSQL instance migrated
  through revision `032` passed the complete suite (`1926 passed, 6 skipped,
  1 third-party deprecation warning`) in 267.95 seconds.

### 2026-09-12: Shadow-Gate Reviewer Idempotency (Closed)

- Migration `033` enforces one immutable shadow review per
  `(tenant_id, decision_id, reviewer)`. The migration fails closed if legacy
  duplicate reviewer submissions exist, preserving append-only history for
  explicit operator remediation rather than deleting or rewriting reviews.
- An identical retry returns the original review ID. A retry that changes the
  reference outcome, evidence IDs, or note is rejected as an immutable-review
  conflict. This prevents duplicate submissions from biasing the shadow
  confusion matrix without claiming reviewer identity is authenticated.
- Verification: a fresh revision-`033` pgvector database passed the complete
  decision-log database module (`8 passed`).

### 2026-09-12: Decision-To-Artifact Provenance Bridge (Closed)

- Migration `034` persists an immutable `(brief_id, tenant_id, artifact_id)`
  bridge only to an already-captured external verification artifact. Standard
  tenant-scoped feedback persists those links after lossless artifact
  validation and durable outcome recording; custom-resolver and unscoped
  compatibility paths do not synthesize registry links.
- Shadow-gate reviews now reject an artifact unless it is both immutable and
  linked to the reviewed decision's brief. This proves basic artifact-to-brief
  provenance mechanically; semantic relevance remains a reviewer attestation.
- Verification: a fresh revision-`034` pgvector database passed the complete
  suite with real E5 and Pyrefly configured (`1943 passed, 5 skipped, 1
  third-party deprecation warning`) in 243.75 seconds.
- Feedback owns one transaction across durable outcome/lifecycle persistence
  and artifact-to-brief linking. A provenance-link failure rolls back the
  outcome rather than leaving an outcome that a later shadow review cannot
  evidence-link. A disposable-database failure-injection test proves the
  rollback leaves no outcome, artifact bridge, or lifecycle event. Verification:
  the post-atomicity full revision-`034` regression passed (`1943 passed, 5
  skipped, 1 third-party deprecation warning`) in 238.30 seconds.

### 2026-09-12: Live E5 Daemon Persistence And Retrieval Proof (Closed)

- The locally running `intfloat/multilingual-e5-base` service exposes the
  strict CHIPS `/embed` and `/embed/batch` contract at 768 dimensions. On a
  fresh disposable pgvector database migrated through revision `032`, the
  real `E5HttpEmbedder` and `HarvesterDaemon` persisted one document vector,
  retained its complete embedding-space identity, passed corpus-readiness
  validation, and retrieved the same record through the matching query space.
- The root database fixture previously had a generic `alembic_url` name that
  was shadowed by a harvester-local no-op fixture, causing explicit database
  tests to receive an empty migration URL. The root fixture is now private
  (`_chips_alembic_url`), so explicit harvester database tests cannot collide
  with local unit-test fixtures. The migration environment receives only the
  scoped disposable URL and restores caller environment values afterward.
- A second proof uses an actual disposable Git repository rather than a mocked
  reader. It commits a source file, runs the default `GitReader` and extractor
  through `HarvesterDaemon`, and verifies canonical E5 persistence plus
  same-space semantic retrieval. This closes the normal local ingestion path
  from repository history to tagged vector retrieval.
- A valid legacy embedding-space record was then rebuilt through the same real
  E5 batch endpoint using `MemoryReembedder`. It reached the configured target
  identity, became retrievable only through that identity, and a second bounded
  run processed zero records. This proves resumable corpus completion without
  treating a legacy vector as target-space evidence.
- Verification: the real E5 tests passed (`4 passed`), then the complete
  harvester suite passed (`522 passed`). This proves normal live-provider
  ingestion, persistence, retrieval, and re-embedding, not recovery from an
  actual E5 interruption during an active daemon run.
- A controlled transport proof then routed `E5HttpEmbedder` to a released
  loopback port. The native `httpx.TransportError` rolled back raw and derived
  writes, left a durable failed lifecycle without an active lease, and the same
  commit subsequently retried through the real E5 endpoint exactly once. This
  proves the adapter's real transport-failure boundary, not an observed
  unplanned E5 service outage.

### 2026-09-12: Real Pyrefly Static-Finding Adapter Proof (Closed)

- `PyreflyCommand` and `execute_pyrefly_check` execute only an argument-vector
  Pyrefly command and retain its canonical command, raw JSON output, stdout,
  stderr, timeout state, and parsed diagnostics. The temporary output path is
  deliberately excluded from the evidence payload so it cannot affect artifact
  identity or replay. Malformed JSON, missing output, timeout, and failed
  execution without diagnostics become explicit unavailable observations;
  they are never treated as a clean finding set.
- Source and configuration paths are normalized to project-relative POSIX form before
  execution; absolute and parent-traversal values are rejected. The real runtime proof
  asserts that Pyrefly's retained raw diagnostics do not contain the current project
  root, preventing host-specific paths from entering the static-finding artifact
  identity.
- A real local Pyrefly invocation checked a disposable source file with a
  deliberate invalid assignment. `VerificationExecutionPlan` declares the
  `PyreflyCommand`, requires an explicit command runner, and retains the
  resulting JSON diagnostic as a failed deterministic static-finding check.
  CHIPS persisted its immutable artifact through `VerificationArtifactRepository`
  and resolved the exact payload on a fresh revision-`032` pgvector database.
  The same result was submitted through `FeedbackModule` and persisted as a
  rejected append-only outcome with a pending human-review candidate. Explicit
  human review promoted that candidate, and a later brief
  in the same scope received the resulting learned constraint as both a hard
  instruction and a `con:<uuid>` evidence item. No static observation can
  activate a learned constraint directly.
- Verification: both real adapter proofs passed (`2 passed`); the combined
  verifier, outcome-feedback, candidate-promotion, and builder slice passed
  (`84 passed`). This does not prove a GoRules/JDM or OTLP trace source, which
  remain configured-runtime blockers rather than synthesized evidence.

### 2026-09-12: Post-Adapter Full Database Regression (Closed)

- A fresh disposable pgvector PostgreSQL instance migrated through revision
  `032` ran the full project suite with real E5 re-embedding and the real
  Pyrefly adapter enabled. Verification: `1942 passed, 5 skipped, 1
  third-party deprecation warning` in 263.06 seconds.
- The five skips remain explicit runtime capability boundaries. This full
  regression proves that the E5, Pyrefly, lifecycle, candidate, and compiler
  additions compose with the existing repository; it does not create evidence
  for unavailable GoRules/JDM, OTLP trace, human-adjudication population, or
  outbound coding-agent execution gates.

### 2026-09-14: Forward Coding-Agent Pilot (One Task, Evidence Recorded)

- A new-feature task was evaluated on the frozen `13c3f88` CHIPS snapshot.
  The control arm received only the user task; the treatment arm received the
  exact persisted CHIPS brief `381a6bae-5c07-4748-9edc-ef70fdeaddce`. The
  hidden acceptance contract was excluded from both agent worktrees.
- The treatment used fewer resources (145 seconds, 13 tool calls, and 768,035
  input tokens) than control (291 seconds, 18 tool calls, and 1,369,553 input
  tokens), but was rejected because it omitted the closed lossless-snapshot
  status vocabulary and could not round-trip `not_provided`.
- Control was accepted: property checks covered all allowed source statuses,
  the unknown-status path failed closed, the actual MCP wire preserved
  `not_provided`, and a targeted `not_provided -> not_configured` mutation was
  killed by control tests. The accepted patch was ported into the shared
  worktree through a root-level RED/GREEN cycle.
- Verification after the port: focused root tests passed (`27 passed`),
  Pyrefly found no errors in the changed modules, and the shared suite passed
  `1796 passed, 195 skipped, 1 third-party deprecation warning`.
- The immutable evaluation artifact is
  `forward-pilot:forward-file-signals-not-provided-v1:control-v3-treatment-v3`
  in the disposable evaluator database. This is one task-level usefulness data
  point, not a product-wide usefulness claim or a promotion of production
  gating.

### 2026-09-14: Forward Runner Launch Contract (Closed)

- `codex_exec_runner` now selects the `codex.cmd` executable shim on Windows
  and passes a copied environment to the child process. When no caller value
  exists, it supplies the live runner PID as `G2S2_CLI_PID`; an explicit caller
  value is preserved. This removes the manual wrapper required by the first
  live pilot while retaining command overrides for other environments.
- Verification: the new subprocess-boundary tests passed (`10 passed`),
  Pyrefly reported no errors, and the shared suite passed `1798 passed, 195
  skipped, 1 third-party deprecation warning`.

### 2026-09-14: Related-Test Brief Retrieval (Implemented, Runtime-Unproven)

- The first forward pilot showed that a treatment brief can omit a
  contract-critical test path even when CHIPS has already harvested co-change
  facts. `BriefBuilder` now derives `retrieved.tests` only from the selected
  code paths' tenant-scoped test counterparts. It never scans or guesses all
  tests when no code path is selected.
- The storage query filters conventional test paths before it applies its
  bounded result limit; results are deduplicated and ordered by co-change
  frequency descending then path ascending. Unsafe historical paths and
  production-to-production counterparts are excluded. The public source state
  is `not_provided` when no selected paths exist, `not_configured` for a
  governor short-circuit, `available` for a non-empty association, and
  `unavailable` when selected paths have no harvested test counterpart.
- TDD/RGR evidence: focused retrieval, builder projection, storage-boundary,
  and runner tests passed (`40 passed, 25 skipped`); the shared suite passed
  `1802 passed, 197 skipped, 1 third-party deprecation warning`; Pyrefly
  reported zero errors in the changed production modules.
- This is an additive deterministic retrieval path, not a test mapping claim
  and not usefulness evidence. Its runtime and agent-value gate is a later
  clean-baseline forward pilot with evaluator-owned property and mutation
  checks.

### 2026-09-14: Evaluator-Owned Forward Verification (Implemented, Runtime-Unproven)

- `ForwardVerificationPlan` now binds a predeclared existing
  `VerificationExecutionPlan` to property and mutation check classifications.
  The plan validates that classifications are unique declared test commands;
  it is evaluator-owned and is never included in either agent prompt.
- `execute_forward_verification` runs only those shell-free commands through a
  runner fixed to the isolated arm worktree. Shell execution and caller CWD
  substitution fail closed. It captures a canonical immutable
  `forward-changed-paths:<sha256>` artifact from the single observed path tuple
  before verification, then derives property and mutation evidence only from
  artifacts cited by the returned verifier result.
- Forward arm plumbing now observes changed paths once after the agent stops,
  passes that same normalized tuple to the verifier callback, and retains it
  in the arm result. This removes the manual glue that previously allowed the
  verifier and changed-path result to drift.
- TDD/RGR evidence: adapter, arm-execution, and Codex runner tests passed
  (`32 passed`); the full suite passed `1812 passed, 197 skipped, 1
  third-party deprecation warning`; Pyrefly reported zero errors in the three
  changed evaluation modules.
- Runtime proof remains pending a clean immutable task snapshot and a real
  four-arm counterbalanced pilot. This does not promote a one-pair diagnostic
  into comparative usefulness evidence.

### 2026-09-14: Clean Immutable Forward Baseline (Implemented, Runtime-Unproven)

- `isolated_forward_baseline` now establishes the only supported source path
  for a new forward pilot: a clean Git repository, an exact 40-character
  commit SHA, and a detached task-scoped worktree below a caller-owned root.
  It rejects tracked and untracked source changes before it creates a
  worktree, verifies that Git resolves the declared SHA exactly, prevents task
  identifiers from escaping the snapshot root, and removes only the snapshot
  it created in a `finally` block.
- Forward evidence provisioning now accepts a `ForwardBaseline`, not an
  arbitrary worktree path, and rejects a baseline bound to another task or
  revision. This keeps the harvester's evidence database, the persisted brief,
  and later treatment/control arm worktrees bound to the same immutable source
  identity.
- TDD/RGR evidence: the new clean-source baseline tests, forward-verifier
  tests, forward-execution tests, and runtime-provisioning tests passed (`105
  passed`); Pyrefly reported zero errors in the changed runtime modules; the
  full suite passed `1817 passed, 197 skipped, 1 third-party deprecation
  warning`.
- The repository remains intentionally ineligible for a new forward-pilot run
  while it has uncommitted work. The next runtime step is to select an
  untouched feature or bug task at a clean committed revision, provision one
  baseline through this boundary, then execute the real four-arm
  counterbalanced comparison with the evaluator-owned verification plan.

### 2026-09-14: Single-Source Forward-Pilot Orchestration (Implemented, Runtime-Unproven)

- `run_clean_forward_pilot` composes the clean baseline, forward evidence
  provisioner, persisted-brief preparation, and existing four-arm dispatch in
  one context. Evidence and every agent arm must originate from the same
  detached snapshot; the arm root cannot be nested in that snapshot.
- The baseline factory now verifies actual Git `HEAD` before the harvester
  reads it. A failed `git worktree add` attempts removal of the intended owned
  path, and a creation/action failure plus cleanup failure is raised as an
  `ExceptionGroup` containing both causes. Successful results retain the
  repository, SHA, evidence target, and harvest count, but never a worktree
  path that has been removed at context exit.
- An independent adversarial review identified those partial-creation,
  metadata-forgery, and stale-result-path defects before closeout; all were
  fixed with regression tests. TDD/RGR evidence: forward baseline,
  orchestration, execution, verifier, and runtime tests passed (`112 passed`);
  Pyrefly reported zero errors in changed production modules and new tests.
  The broader legacy `test_replay_evaluation.py` still has 12 pre-existing
  Pyrefly fixture errors, recorded as unrelated static-test debt. The full
  suite passed `1824 passed, 197 skipped, 1 third-party deprecation warning`.
- Runtime proof remains pending a clean committed source repository, a fresh
  disposable evaluator database, and a non-partially-implemented task. This
  implementation does not treat a local unit-test run as a coding-agent value
  claim.

### 2026-09-14: Forward Brief Compiler Provenance (Implemented, Runtime-Unproven)

- Migration `036` adds nullable `forward_compiler_revision` only to the
  existing `cortex_briefs` row. Normal briefs are unchanged. A forward brief
  can receive this value only after its lossless snapshot exists; the write is
  idempotent for the same full lowercase SHA and rejects a conflicting rewrite.
- The forward snapshot resolver now reads the snapshot and compiler SHA
  atomically from that row. It no longer accepts caller-provided provenance.
  Missing, malformed, foreign, or task-mismatched compiler provenance fails
  closed before an arm starts. Preparation records the observed compiler SHA,
  execution requires it, and pilot persistence preserves it in the immutable
  result manifest.
- This closes the discovered post-task compiler leak: a current checkout
  cannot label a brief as having been compiled by the task baseline merely by
  supplying a matching string. TDD/RGR evidence: snapshot repository,
  migration, preparation, resolver, execution, artifact, and orchestration
  tests passed (`70 passed`); migration DAG reports `036 (head)`; Pyrefly
  reports zero errors in changed production modules; the full suite passed
  `1834 passed, 197 skipped, 1 third-party deprecation warning`.
- Runtime proof still requires a subprocess that actually invokes the compiler
  from the frozen baseline checkout and records its observed Git SHA. No
  forward pilot may run until that adapter supplies the durable provenance row.

### 2026-09-14: Baseline Compiler Adapter (Implemented, Runtime-Unproven)

- `compile_forward_brief_in_baseline` invokes only the frozen checkout's
  `chips.mcp.server.get_context_brief` through a shell-free Python subprocess
  whose working directory is the validated baseline worktree. It passes the
  normal high-level task input by JSON stdin, accepts only one canonical brief
  UUID result, records the observed baseline SHA through the durable snapshot
  repository, then re-resolves that snapshot before returning a treatment
  `PersistedBrief`.
- The adapter rejects a changed baseline `HEAD` before process/database use,
  malformed output before provenance writes, and mismatched persisted
  provenance after the write. Focused baseline-compiler tests passed (`3
  passed`); the combined forward provenance/orchestration stack passed (`82
  passed`); Pyrefly reported zero errors in the adapter; the full suite passed
  `1837 passed, 197 skipped, 1 third-party deprecation warning`.
- Local dependency preflight found a listening disposable PostgreSQL endpoint
  and E5 endpoint, but no ambient `CHIPS_DB_URL`. The remaining purity gate is
  baseline-source harvesting: the existing evidence provisioner currently
  constructs the harvester from the evaluator checkout. A matching baseline
  harvester subprocess must replace that path before a real pilot is run; a
  current-source harvester would make the compiler proof insufficient.

### 2026-09-14: Baseline Harvester Adapter (Implemented, Runtime-Unproven)

- `provision_forward_evidence_in_baseline` first checks the frozen worktree's
  actual `HEAD`, then applies the evaluator-owned fresh-target and migration
  lifecycle, and finally invokes only the frozen checkout's
  `chips.ops.harvest.build_daemon` in a shell-free subprocess. The task-scoped
  target URL and baseline repository path cannot be overridden through daemon
  arguments.
- The daemon receives the declared bounded `backfill_limit` and an explicit
  `embedding_environment`; therefore its E5 provider identity is supplied as
  input rather than inherited accidentally from the evaluator process. Its JSON
  output must contain one non-negative harvested count or evidence provisioning
  fails closed.
- TDD/RGR evidence: normal lifecycle, revision rejection, malformed output,
  and harvest-limit propagation tests passed (`5 passed`); Pyrefly reported
  zero errors in the adapter and tests. The full suite passed `1842 passed,
  197 skipped, 1 third-party deprecation warning`. The frozen source's real
  `build_daemon` signature was independently inspected and accepts the adapter
  contract.
- Runtime proof remains pending creation of a fresh task-scoped disposable
  PostgreSQL database, migration through `036`, and execution against the
  listening local E5 endpoint. This is evidence provisioning only: no coding
  agent has been dispatched and no usefulness conclusion is claimed.

### 2026-09-14: Frozen-Source Evidence And Brief Runtime Proof (Completed)

- The clean frozen checkout at
  `13c3f886b485bef8a3a8b252bae539a6493c6524` was executed against a newly
  created task-scoped database,
  `chips_replay_forward_file_signals_not_provided_v1_v4`. The evaluator first
  proved the target was fresh, applied migrations through `036`, and then
  invoked the frozen harvester with the declared E5 configuration. It
  harvested `128` facts.
- The treatment compiler then ran from the same frozen checkout against the
  same evidence database. It persisted brief
  `53f51ce3-a658-4121-b08d-4a85adf42fd5` and atomically recorded the exact
  compiler revision above. The stored lossless snapshot and compiler
  provenance were queried directly after the subprocess completed.
- The run exposed and fixed two adapter boundary defects before the successful
  proof: a `src/` checkout was not importable with `cwd` alone, and a minimal
  child environment prevented Psycopg's Windows runtime dependencies from
  loading. Both baseline adapters now put frozen `src` first on `PYTHONPATH`,
  retain OS runtime variables, remove ambient `CHIPS_*` configuration, and
  explicitly inject the task evidence database and declared settings. Nine
  focused boundary tests and 53 broader forward-pilot regression tests pass;
  Pyrefly reports zero errors in the modified production modules.
- This proves source, evidence, and compiler provenance for the treatment
  artifact. It does not yet prove CHIPS usefulness: no coding-agent arm has
  been dispatched. The next gate is an executable evaluator-owned launcher
  with predeclared acceptance, property, mutation, static, and changed-path
  verification.

### 2026-09-14: Forward File-Signal Evaluator Properties And Mutations (Completed)

- The evaluator-owned standalone artifact at
  `tests/evaluation/test_forward_file_signals_contract.py` imports candidate
  `src/` from its current worktree, rather than using pytest configuration from
  the evaluator checkout. A direct run fails on the frozen baseline and passes
  on the task implementation, closing a discovered hidden-test import leak.
- It verifies absent/empty candidate inputs, governor short-circuit behavior,
  lossless status snapshot round trips, unknown-status fail-closed decoding,
  and MCP wire preservation of `file_signals`.
- `forward_mutations.py` applies each predeclared mutant to a private copy of
  only the candidate `src/` tree. It rejects missing or ambiguous anchors and
  never mutates the arm worktree. The unmutated evaluator passed and killed all
  four contract mutants: no-candidate status, governor status, MCP omission,
  and unknown snapshot-status coercion.

### 2026-09-14: Executable File-Signal Pilot Boundary (Implemented)

- `forward_file_signals_plan.py` freezes the task prompt and the complete
  evaluator plan: targeted compiler/MCP/snapshot regression tests, full-suite
  regression, external property contract, targeted mutations, and Pyrefly.
  The evaluator scripts remain outside every agent worktree and are never part
  of either arm prompt.
- `forward_file_signals_runner.py` composes frozen harvest/compile callbacks,
  fresh Codex arms, lossless artifact persistence, and counterbalanced result
  persistence. Artifact storage is intentionally lazy: the disposable target
  does not exist until frozen provisioning has migrated it. The runner also
  separates the nonblank internal artifact tenant from the currently
  unscoped source-data tenant, preserving existing evidence rather than
  pretending it is tenant-scoped.
- `python -m chips.evaluation.forward_file_signals_cli` is the explicit
  operator entrypoint. It requires the frozen revision, disposable
  task-scoped database URL, evaluator/worktree roots, E5 identity, and
  reproducibility identities; it does not inherit ambient CHIPS configuration.
- TDD/RGR verification for this boundary: focused tests cover
  evaluator-plan completeness, all four mutations killed through the runnable
  entrypoint, lazy database access/closure, and explicit CLI configuration.
  Pyrefly reports zero errors in the new production modules. A real
  counterbalanced Codex dispatch subsequently ran and was invalidated below;
  no usefulness conclusion is claimed before a verifier-clean baseline has
  completed both arms and persisted verification artifacts.

### 2026-09-14: First Dispatch Invalidated By Baseline Preflight Finding

- The first four-arm dispatch completed and persisted its brief, changed-path,
  verifier, and result artifacts in the disposable v5 database. It is not a
  usefulness result: every arm was rejected while the task-specific regression
  suite passed, because the chosen frozen revision already had 51 unrelated
  full-suite failures and unresolved `flashrank` static-analysis diagnostics.
- This exposed a harness requirement rather than an agent defect. Future
  dispatches now run a baseline preflight after frozen evidence/brief
  provisioning and before the first agent arm. It excludes the intentionally
  failing property/mutation task checks, but requires the frozen base's normal
  regression and static checks to be accepted. A rejection raises before any
  agent dispatch, preserving cost and preventing invalid comparisons.
- Each rejected preflight is also persisted as a `forward_pilot_preflight`
  artifact before dispatch is stopped. It retains the evaluation identity,
  frozen worktree, and canonical verification payload, so an invalidated pilot
  cannot disappear merely because no arm was run.
- The preflight rejects a vacuous plan with no ordinary check after those
  task-specific checks are removed. Its subprocess runner also discards caller
  environments and binds `PYTHONPATH` to the candidate worktree's `src/`, so a
  newer evaluator checkout cannot silently supply compiler code to an older
  frozen test and migration schema.
- The full-suite command now has both a per-test `pytest --timeout=30` guard
  and a 120-second evaluator subprocess ceiling. This bounds fixture and
  collection deadlocks that `pytest-timeout` alone cannot reliably stop.
- The next experiment must use a clean, immutable base revision whose ordinary
  verifier plan is green. The v5 records remain append-only evidence of the
  invalidated run; they must not be used to claim a CHIPS advantage or
  disadvantage.

### Verifier Durability Pilot Preparation

- A second evaluator-owned candidate is prepared for deterministic durability
  adverse events. Its primary regression scope is the verifier test surface;
  static analysis is limited to `src/chips/verifier`; the full suite remains a
  frozen-base health gate rather than a task-relevance proxy.
- The external contract proves no-file unknown handling, half-open adverse-event
  windows, mature clean windows, and immature windows. Its targeted mutation
  runner kills the three corresponding high-risk mutants.
- This preparation is not a pilot result. Dispatch remains blocked until an
  immutable pre-feature base passes the ordinary task-scoped baseline preflight.
- The durability runner now uses the same generic pilot lifecycle as the
  file-signals experiment, including frozen evidence, source-isolated checks,
  append-only rejection artifacts, counterbalanced dispatch, and persistence.
- On 2026-09-15, the complete offline unit suite passed (`1109 passed`, `3`
  explicitly skipped unavailable-backend tests). This is a regression signal,
  not a substitution for a disposable PostgreSQL baseline or a measured
  two-arm pilot result.
- Pyright reports zero diagnostics for the forward-evaluator modules added for
  both pilots. This is supplemental local static evidence only: the required
  Pyrefly gate remains unverified because the shared virtual-environment link
  is inaccessible to `uv` in this session.
- A disposable PostgreSQL 17 cluster was successfully started locally on
  `127.0.0.1:5548` and reached Alembic migration `001`, proving the test URL
  and fixture admission path. It cannot satisfy the CHIPS database contract:
  the installed distribution has no `pgvector` `vector.control` file, so the
  required `CREATE EXTENSION vector` fails. The migration must not be weakened
  or skipped for this evaluator; runtime proof requires a pgvector-capable
  PostgreSQL endpoint.

### 2026-09-16: Local Pgvector Runtime Restored (Runtime-Proven)

- Official `pgvector` `v0.8.6` was compiled against the installed PostgreSQL
  `17.4` server and installed through an Administrator-approved Windows step.
  The server now exposes `vector.dll`, `vector.control`, and the extension SQL
  files in its PostgreSQL 17 directories.
- A user-owned disposable PostgreSQL instance on `127.0.0.1:5548` accepted
  `CREATE EXTENSION vector` and reported extension version `0.8.6`.
- The verifier durability/database gate passed against that instance:
  `32 passed`. The complete database-backed repository test suite then passed:
  `2065 passed, 11 skipped, 1 third-party deprecation warning` in `87.89s`.
- This removes the local pgvector and migration-harness blocker. It does not
  claim a forward-pilot usefulness result: a fresh immutable task baseline,
  evaluator preflight, and counterbalanced coding-agent dispatch remain
  separate completion gates.

### 2026-09-16: Live E5 Harvester Recovery Proof (Runtime-Proven)

- The explicit local E5 endpoint at `127.0.0.1:38002` returned a real
  normalized embedding with the declared `intfloat/multilingual-e5-base`,
  `1.0.0`, 768-dimensional identity.
- Against the disposable PostgreSQL 17 + pgvector database,
  `tests/harvester/test_daemon_runtime_e5.py` passed (`4 passed`, 22.94s).
  The exercised path includes real GitReader ingestion, E5 persistence and
  same-space retrieval, bounded re-embedding convergence, and a native HTTP
  transport failure followed by a clean retry.
- This closes the prior live-provider interruption evidence gap for the daemon
  path. Bounded replay-controller lifecycle proof and a counterbalanced
  forward coding-agent evaluation remain distinct gates.

### 2026-09-16: Raw-Truth Rebuild Identity Reconfirmed (Runtime-Proven)

- `tests/harvester/test_git_ingestion.py` passed against the same disposable
  pgvector database (`14 passed`, 17.77s). It replays raw commit history,
  clears derived projections, rebuilds from raw truth, and compares the
  resulting defect corpus, co-change pairs, file signals, and snapshots.
- Together with the full database suite and live E5 failure/retry exercise,
  this is live evidence for idempotent raw truth and rebuildable projections.
  It does not substitute a measured forward usefulness evaluation.

### 2026-09-16: Live Verification And Regression-Prevention Closure

- `tests/db/test_test_execution_artifact_flow.py` passed against the
  pgvector-capable disposable database. It proves observed test execution,
  immutable artifact capture, deterministic accepted outcome persistence, and
  the append-only `submitted -> verifying -> accepted` lifecycle.
- `tests/db/test_constraint_candidate_repository.py::test_review_constraint_candidate_promotes_when_verifier_is_bad`
  passed. A bad verifier observation creates reviewable candidate evidence and
  reaches an active constraint only through explicit human promotion.
- `tests/db/test_outcome_repository_db.py::test_verified_regression_requires_review_before_it_reaches_future_briefs`
  passed. It proves candidate review, matching future-brief injection,
  persisted provenance, supersession audit, and unrelated-scope exclusion.
- These are runtime proofs for Programs 2 and 3. They do not yet establish
  comparative coding-agent usefulness.

### 2026-09-16: Forward Durability Pilot Baseline Incompatibility (Blocked)

- The evaluator CLI now has a real module entrypoint, proven by a subprocess
  test. Frozen-harvester subprocess failures now retain their exit code and
  stderr rather than discarding the diagnostic.
- A clean pre-feature source at
  `92bd2fff071c4024b1b167bdfe3ae29c1d8c36a6` reached fresh-target migration
  but correctly failed before any agent arm: its historical `build_daemon`
  requires legacy `ollama_base_url` and `ollama_model` arguments, while the
  evaluator requires the explicit E5 contract. The compatibility failure is
  now surfaced losslessly.
- No fallback to Ollama was applied. A forward pilot remains blocked until an
  E5-era clean pre-feature task baseline is selected or a separately reviewed
  source-capability contract is introduced. No usefulness conclusion follows
  from this preflight failure.

### 2026-09-16: Recovery Persistence Runtime Proof (Runtime-Proven)

- The daemon recovery fixture passed against the local PostgreSQL 17 + pgvector
  endpoint: `tests/db/test_harvester_daemon_recovery_db.py` (`1 passed`,
  0.89 seconds). It proves provider-failure rollback and exactly-once retry
  convergence, not replay-controller invocation.
- The durable replay primitives also passed: `tests/db/test_harvester_status_repository.py`
  and `tests/db/test_harvester_replay_checkpoint_repository.py` (`10 passed`,
  2.89 seconds). They prove checkpoint terminal persistence, atomic owned
  replay finalization, and stale-lease fencing against real PostgreSQL state.
- The controller's bounded decision path remains covered by deterministic unit
  tests over these runtime-proven primitives. An observed external-process
  interruption that invokes the controller has not been synthesized or claimed.

### 2026-09-16: Replay-Controller Failure Boundary (Runtime-Proven)

- `tests/db/test_harvester_recovery_controller_db.py` passed against the local
  PostgreSQL 17 + pgvector endpoint (`1 passed`, 0.54 seconds). It composes the
  real controller with durable status/checkpoint repositories and injects a
  replay transport interruption after checkpoint persistence.
- The test proves the controller preserves the underlying transport failure as
  a cause, blocks only its owned lease, clears `active_run_id`, and persists a
  failed checkpoint with `manual_resume_required`. Pyright reports zero
  diagnostics for the test.
- This closes the replay-execution interruption boundary only. It is not a
  claim of an observed unplanned process crash, malformed cursor recovery, or
  complete all-boundary lifecycle proof.
- The same runtime fixture also proves stale-lease fencing before replay: an
  expired persisted heartbeat produces `manual_repair`, changes durable status
  to `blocked`, and never invokes the replay daemon. The composed recovery
  database suite passed (`12 passed`, 2.54 seconds) and Pyright is clean.
- The fixture also proves bounded replay success (`3 passed`, 0.83 seconds):
  the controller calls replay with terminal status finalization disabled, then
  atomically persists matching `succeeded` status and checkpoint rows. This is
  not a claim about malformed revision handling or unplanned provider outages.
- It also proves explicit manual resume (`4 passed`, 1.10 seconds): a blocked
  run remains inert until `resume_blocked()` receives an operator-approved
  range, then converges through the same durable status/checkpoint path.
- The composed recovery matrix passed (`15 passed`, 2.99 seconds), covering
  daemon rollback/retry, controller success and interruption, stale-lease
  fencing, manual resume, checkpoints, and owned status transitions.
- `uv` could not refresh the shared Windows `.venv/lib64` symbolic link because
  of an access denial. Running the identical test through the configured
  CPython 3.13 interpreter passed, so the failure is recorded as environment
  harness debt rather than evidence against the recovery path.
- Program 1 now has live daemon rollback/retry evidence and live durable replay
  persistence evidence on the disposable pgvector endpoint. Its final
  completion gate still requires an observed controller-driven interruption at
  every lifecycle boundary; that must not be inferred from storage fixtures.
  The forward coding-agent evaluation remains a distinct usefulness gate and
  still requires a clean E5-era pre-feature baseline.

### 2026-09-16: Malformed Replay Revision Boundary (Runtime-Proven)

- `tests/db/test_harvester_recovery_controller_db.py` now composes the real
  `GitReader` with the recovery controller and durable PostgreSQL repositories.
  An invalid explicit start revision is rejected by Git itself; the controller
  persists a failed checkpoint, fences its owned status to `blocked`, clears
  `active_run_id`, and records `manual_resume_required`.
- The focused recovery matrix passed `17 passed` in `3.62s` against the local
  PostgreSQL 17 + pgvector endpoint. Pyright reported zero diagnostics for the
  changed database test.
- This proves the explicit malformed Git revision boundary. It does not claim
  pre-validation of all Git revision syntax, recovery from an unplanned process
  crash, or complete lifecycle-boundary coverage.

### 2026-09-16: Distinct Verifier Terminal States Reconfirmed (Runtime-Proven)

- `tests/db/test_verification_lifecycle_repository.py::test_verified_outcome_lifecycle_persists_every_terminal_state`
  passed (`3 passed`, `0.95s`) against the local PostgreSQL 17 + pgvector
  endpoint. The parameterized durable lifecycle covers an accepted test
  observation, an unavailable trace observation mapped to `inconclusive`, and
  an empty observation set mapped to `verification_unavailable`.
- Each terminal row retains the exact `VerificationResult` payload and links
  to its outcome ID. This is a runtime confirmation of distinct durable states,
  not a claim that external trace or rule services are configured.

### 2026-09-16: Immutable Learning Replay Determinism (Runtime-Proven)

- `tests/db/test_learning_service_db.py` now recomputes feedback scores twice
  from the same accepted outcome, captured source projections, verification
  payload, and policy snapshot. The second persisted row set must be exactly
  equal to the first; the test passed against local PostgreSQL 17 + pgvector.
- The related outcome/lifecycle database suite passed `20 passed` in `4.22s`.
  Pyright reported zero diagnostics for the changed replay test.
- This proves deterministic replay of the implemented feedback projection. It
  does not introduce online learning, semantic judging, or any automatic hard
  constraint activation.

### 2026-09-16: Replay-Finalization Failure Consistency (Runtime-Proven)

- A real database failure-injection test found that an exception in replay
  finalization could leave its checkpoint `running` after the status had become
  `blocked`. `HarvesterStatusRepository.mark_blocked` now terminalizes an owned
  running checkpoint as `failed` with the same error and
  `manual_resume_required` in the status transaction.
- The new test was red before the change and green after it. The controller,
  checkpoint, status, daemon-recovery, and controller-unit matrix passed
  `37 passed` in `4.28s`; Pyright reported zero diagnostics for the changed
  production and database test files.
- This closes the observed finalization-error consistency hole. It does not
  claim atomic recovery when the PostgreSQL connection itself is unavailable;
  that failure requires an independent operational fault-injection boundary.

### 2026-09-16: Checkpoint Terminal-Write Fallback (Runtime-Proven)

- A companion database test injects failure into the checkpoint writer after a
  real running checkpoint has been persisted. The status repository's blocked
  transaction still closes that checkpoint as `failed`, preserving the exact
  failure reason and `manual_resume_required` remediation.
- The focused recovery matrix passed `38 passed` in `4.04s`; Pyright remained
  clean. This is a regression proof for the same transactional guarantee, not
  a claim that a lost database connection can itself be recovered atomically.
- The complete database suite also passed `76 passed` in `41.16s` (one
  third-party deprecation warning), covering the shared status transition
  beyond the recovery-controller matrix.
- The full suite subsequently passed `2075 passed, 11 skipped` in `64.57s`
  against the same local PostgreSQL 17 + pgvector endpoint. The skips are
  explicit unavailable-backend paths, not hidden failures.
