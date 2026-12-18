# Known Limitations and Deferred Design Debt

Recorded as part of the Gap 1–5 implementation review (2026-05-26).
These are accepted risks, not oversights. Each has a stated condition under which it becomes a defect.

---

## L1 — tenant_id=None permits cross-tenant reads

**Location:** `src/chips/compiler/retrieval.py` — all four retrieval functions
**Behavior:** `tenant_id=None` applies no tenant filter. Any caller that omits the parameter
receives results across all tenants.
**Production gate:** `CHIPS_REQUIRE_TENANT_ID` environment variable forces a `ValueError` at
`BriefBuilder.build()` entry. All production deployments must set this variable.
**When it becomes a defect:** Any production entrypoint that does not enforce
`CHIPS_REQUIRE_TENANT_ID`, or any internal path (scheduled jobs, backfill scripts) that
calls `build()` directly without the env var set.
**Follow-up:** Consider a shared `_apply_tenant_clause(conditions, params, tenant_id)` helper
and a `@require_tenant` decorator for public entrypoints.

---

## L2 — Tenant predicates are hand-written in many queries, with two meanings of `None`

**Location:** (re-audited 2026-12-13 on c67ce59; the original location, the four functions in
`src/chips/compiler/retrieval.py`, is stale: they now delegate to `harvester/storage.py`, which uses the
helper.) The helper the original follow-up proposed exists: `src/chips/tenant.py` (`build_tenant_scope`,
`apply_tenant_clause`). Hand-written clauses remain in the compiler, memory, verifier, harvester and MCP
tool repositories; the full site list is in the design note
`Z:\claude\chips\plans\2026-12-13-tenant-predicate-helper.md`.
**Behavior:** Two meanings of `tenant_id=None` are in use. *Any* (L1): `None` adds no tenant filter.
*Exact*: `None` matches only untenanted rows (`tenant_id IS NULL`, or `IS NOT DISTINCT FROM`), as in
`brief_snapshot_repository.py`, `learning_replay_repository.py` and `mcp/tools/briefs.py`
(`_tenant_clause`). In a dozen queries (for example `brief_evidence_bundle_repository.py:22-25`,
`verifier/verifier.py:57-60`) `build_tenant_scope` supplies the parameters while the SQL clause is
written again by hand beside it, so the two must be kept in step by hand.
**When it becomes a defect:** The first edit that copies the wrong meaning (*Any* where *Exact* was
meant widens tenant access, reopening L1 for that query), or changes the hand-written clause and not
the parameters beside it.
**Follow-up:** two helpers returning SQL and parameters together (`tenant_any`, `tenant_exact`), used
first where the clause is duplicated beside `build_tenant_scope`; design note above, for review before
code.

---

## L3 — not_configured overloaded for missing caller input (file_signals)

**Location:** `src/chips/compiler/builder.py` — `file_signals_status` assignment
**Behavior:** `not_configured` is used when no `files` argument is passed to `build()`. The
same vocabulary is also used for missing env vars (`SIGNOZ_API_URL`, `DBOS_DB_URL`).
The `detail` field disambiguates (`"no files provided to build()"`), but the status term
itself implies infrastructure misconfiguration rather than caller omission.
**When it becomes a defect:** Any consumer that branches on `status == "not_configured"` and
treats all cases identically.
**Follow-up:** Introduce `"not_provided"` as a distinct status value for caller-supplied
inputs in a future schema version (increment `schema_version`).

---

## L4 — cortex_brief_outcomes has no foreign key to cortex_briefs

**Location:** `migrations/versions/004_add_brief_outcomes_table.py`
**Behavior:** Outcome rows reference `brief_id` by value with no FK constraint. Outcomes for
deleted or non-existent briefs are retained.
**When it becomes a defect:** The first feature that uses outcome counts or ratios as a
confidence signal. Orphan rows inflate denominators or introduce phantom confidence.
**Follow-up:** Add FK constraint (with `ON DELETE SET NULL` or `ON DELETE CASCADE`) when
brief deletion becomes a supported operation. Add a background cleanup job or view that
excludes orphan outcomes.

---

## L5 — BriefOutcomeRepository.record() permits duplicate submissions

**Location:** `src/chips/memory/outcome_repository.py`
**Behavior:** No `UNIQUE` constraint exists on `(brief_id, outcome)` or any compound key.
Callers can submit the same outcome for the same brief multiple times.
**When it becomes a defect:** Any aggregation over outcomes (acceptance rate, confidence
score) that does not deduplicate by caller or timestamp.
**Follow-up:** Add a unique constraint or explicit deduplication query at the first
aggregation consumer. Alternatively, add `actor_id` to the outcomes table and unique-index
on `(brief_id, actor_id)` if per-actor idempotency is the right model.

---

## L6 — Source probes are synchronous and block every brief build — ✅ RESOLVED

> **Resolved** via a short-TTL probe cache on `BriefBuilder`. `_probe_cached` reuses the last
> `probe_runtime()` / `probe_workflow()` result for `_PROBE_CACHE_TTL_SECONDS` (30s) instead of
> re-probing on every `build()`, so repeated builds within the window no longer pay the probe
> timeout. A TTL cache was chosen over `asyncio.gather` deliberately: the module has no other
> async code, so wrapping two blocking calls in a thread pool for one call site adds more
> machinery than the problem warrants. Covered by `test_build_probes_runtime_and_workflow_on_first_call`,
> `test_build_does_not_reprobe_within_ttl_window`, and `test_build_reprobes_after_ttl_expires`
> in `tests/compiler/test_builder.py`. Original report below.

**Location:** `src/chips/compiler/builder.py` — `probe_runtime()` and `probe_workflow()`
**Behavior (original):** Every `build()` call blocked on two sequential network probes.
`probe_runtime` has a 1s HTTP timeout; `probe_workflow` has a 2s connect timeout.
**Worst case:** ~3s of additional latency per build when both sources are slow but reachable.
**When it becomes a defect:** Any SLA on brief generation latency below ~4s.
**Follow-up done:** Cached probe results with a short TTL (30s). Concurrency via
`asyncio.gather` was considered and rejected as heavier than needed for this one sync call site.

---

> Limitations below (L7–L10) were added on 2026-05-31 during the branch reconciliation of
> `feat/evidence-hypothesis-primitives`, after the Phase 0 substrate (`c79bd74`) and the
> feedback/health/learning batch (`ab14476`) landed. They are accepted for the foundation
> merge and tracked as follow-up slices.

---

## L7 — Finding evidence IDs are still positional (`finding:{index}`) — ✅ RESOLVED

> **Resolved** by commit `2e1231e` ("feat(builder): stable find:<content-hash> IDs for soft
> findings (Slice 0, §A)", 2026-05-31). `evidence.finding_evidence_id(finding)` now produces
> `find:<content-hash>` from the exact per-kind normalized field set locked in contract §A;
> `_extract_brief_signals` threads `(find_id, text)` pairs throughout and the old
> `SoftContextItem(item_id=f"finding:{index}")` call site no longer exists. Cross-build
> stability, order-independence, and no-collision-across-kinds are covered by
> `tests/unit/test_finding_evidence_ids_wiring.py` (53 tests across the related suite green).
> Original report below.

**Location:** `src/chips/compiler/builder.py` — `SoftContextItem(item_id=f"finding:{index}")`
**Behavior (original):** Findings were assigned position-based IDs, not the stable
`find:<content-hash>` scheme mandated by the Phase 1 contract §A. The same finding got a
different ID across two builds whenever upstream ordering changed.
**When it becomes a defect:** Any cross-build ID matching — write-back reinforcement, hypothesis
`cited_evidence` validation, or de-duplication — keyed on a finding ID. §A calls this fix the
mandatory prerequisite "before anything else in this phase."
**Follow-up done:** Slice 0 (D2) — threaded the structured finding dict through
`_extract_brief_signals` and assigned `evidence.finding_evidence_id(...)` over a per-kind
normalized field set (locked in contract §A). Removes this limitation.

---

## L8 — Learning adjustment can trip the governor on the confidence-fallback path — ✅ RESOLVED 2026-05-31

> **Resolved** by extracting `_apply_learning_adjustments` (sets only
> `learning_adjustment`, never mutates `confidence`). The governor now always reads the
> raw retrieval score per its contract, and the ranker no longer double-counts the
> adjustment. See `tests/unit/test_learning_governor_decoupling.py`. Original report below.


**Location:** `src/chips/compiler/builder.py` (learning applied to `memory["confidence"]`) →
`src/chips/compiler/governor.py` (mean-confidence short-circuit)
**Behavior:** `BriefLearningService` adjusts each memory's `confidence` from outcome history.
The governor keys on `similarity` when present, but **falls back to `confidence`** when it is
absent — so on that fallback path accumulated feedback (+0.05/acceptance, up to +0.5) can push
mean confidence over the governor threshold and short-circuit secondary evidence (file_signals,
diffs, structural).
**When it becomes a defect:** Any retrieval path that returns memories without a `similarity`
score; learned-good memories then silently suppress fresh evidence sources.
**Follow-up:** Either always populate `similarity`, or have the governor ignore the
learning-adjusted component of confidence. The learning loop itself is sanctioned — see roadmap
§3.3. Tracked as D3.

---

## L9 — Constraint substrate lacked an MCP surface — ✅ RESOLVED

> **Resolved.** The MCP/operator surface now exists via
> `src/chips/mcp/tools/constraints.py` and `src/chips/mcp/modules/constraints.py`,
> with bus registration in `src/chips/mcp/bus.py`. Agents can now inspect, add,
> and retire tenant-scoped constraints through `get_constraints`,
> `add_constraint`, and `retire_constraint`. The remaining work is higher-level
> write-back/review-queue plumbing, not raw operator reachability.

---

## L10 — Harvester enrichment tests assume undeclared optional analyzers — ✅ RESOLVED

> **Resolved.** `vulture` and `griffe` are now declared dependencies (commit `831b6af`), and
> `pyrefly` is declared as well (enrichment-reliability slice, `slice/enrich-reliability`). All
> three are installed via `uv sync`, so the detector tests no longer depend on ambient tooling.
> Original report below.

**Location:** `tests/harvester/enrichment/test_dead_code.py`, `test_api_surface.py`
**Behavior (original):** The detectors degrade gracefully (`dead_code.py` returns `[]` when
`vulture` is absent; `api_surface.py` needs `griffe`), but `vulture` and `griffe` were **not
declared** in `pyproject.toml` / `uv.lock`. With the tools absent the detectors returned nothing
and 10 tests failed (`assert 'unused_a' in set()`).
**Follow-up done:** declared the deps; additionally, the enrichment-reliability slice replaced
the silent empty-on-failure behaviour with an explicit `AnalyzerStatus` (`ok` / `not_installed`
/ `failed` / `timed_out` / `skipped`). `dead_code` / `api_surface` expose a `last_status`
property; `pyrefly`/`type_checker` add a `status` key to their result dict; the pipeline
surfaces all of these via `EnrichmentResult.analyzer_status`. A genuine clean run (`ok`,
findings empty) is now distinguishable from a non-result, upholding "Evidence > Guessing".

---

## L11 — Several enrichment analyzers swallowed failures — ✅ SUBSTANTIALLY RESOLVED

> **Resolved for the currently audited analyzers/enrichers.** `semgrep`,
> `security` (bandit), `architecture` (import-linter), `clones` (jscpd),
> `complexity` (lizard), `joern`, `api_surface` (griffe), `dead_code`
> (vulture), `coverage_reader`, `ownership`, `semble`, `graphify`,
> `scope_memories`, `cochange`, `git_diff`, `code_embed`, `refactoring`,
> and `defect` now expose truthful status and the pipeline propagates it
> through `EnrichmentResult.analyzer_status` where applicable.
> Empty results no longer automatically imply a clean run for these audited
> surfaces.
>
> **Remaining caution:** this closes the false-clean behavior for the analyzers
> named in this limitation. It does not claim every present or future analyzer in
> the repo already follows the contract without audit.

---

## L12 — Anti-regression review queue is durable, but not yet verifier-driven end to end

**Location:** `src/chips/mcp/tools/hypotheses.py`,
`src/chips/compiler/constraint_candidate_repository.py`
**Behavior:** Rejected hypotheses now persist durable `ConstraintCandidate`
review rows and can be listed/reviewed later. The review queues now surface
linked source-brief verifier outcomes when present, support verifier-status
filtering, apply verifier-aware review ordering, and expose measurable backlog
and review-latency summaries for operators. Accepted outcomes now reinforce
only the cited memories from the durable accepted-hypothesis payload, and only
accepted outcomes enqueue retire suggestions from `resolved_constraint_ids`, but
CHIPS still does not perform automatic retirement logic from those outcomes.
Human review and manual promotion remain the controlling mechanism.
**When it becomes a defect:** The first workflow that expects accepted/rejected
execution outcomes to automatically retire constraints, reinforce known-good
signals, or otherwise close the anti-regression loop without explicit operator
action.
**Follow-up:** Tie queue review semantics to the eventual verifier/human-outcome
path, while preserving the invariant that no active constraint is created
without manual confirmation through `add_constraint`.

> **2026-08-08 update:** The feedback/outcome path now persists
> `accepted_hypothesis_id` and `resolved_constraint_ids`, accepted outcomes
> now durably enqueue retire suggestions for manual review, and both review
> queues now expose verifier-aware prioritization plus measurable backlog and
> review-latency summaries, including threshold-based warning/escalation
> status for stale or slow manual review. Manual candidate promotion is now
> also a coherent one-step operator action: `review_constraint_candidate`
> can create the active constraint from the queued candidate and mark the
> queue row promoted in the same reviewed flow, instead of requiring a split
> `add_constraint` + review sequence. Targeted DB-backed proof is now green
> for the verifier shadow path, candidate queue linkage, candidate promotion,
> and outcome-authority / retire-suggestion persistence. Accepted-hypothesis
> authority now uses the same string `hypothesis_id` contract emitted by
> `submit_hypotheses`, and feedback/outcome recording now validates that ID
> against a durable per-brief ranked-hypothesis record instead of trusting an
> unconstrained string or UUID-shaped surrogate. This still does
> **not** close the limitation: CHIPS lacks automatic reinforcement/
> retirement semantics as an end-to-end controlling loop.
>
> **2026-08-09 update:** Accepted outcomes now automatically reinforce only the
> cited memories from the durable accepted-hypothesis payload, using
> `cortex_brief_hypotheses.payload` joined by both `brief_id` and
> `accepted_hypothesis_id`. DB-backed proof now covers the
> hypothesis-specific payload join so the learning path no longer relies on a
> nonexistent outcome-table payload column or a brief-wide join that could
> select the wrong hypothesis. The limitation remains open because automatic
> retirement semantics and the full verifier-driven controlling loop are still
> not closed.
>
> **2026-08-09 update (retire enqueue gate):** `record_with_ack()` now enqueues
> retire suggestions only for `accepted` outcomes. Rejected and ignored outcomes
> no longer create retire-review artifacts just because `resolved_constraint_ids`
> were present, and DB-backed proof now covers both first-write and idempotent
> replay for those non-accepted paths. The limitation remains open because the
> system still stops at accepted-only suggestion generation plus manual review;
> it does not automatically retire constraints or close the full verifier-driven
> control loop.
>
> **2026-08-09 update (pending-only retire review):**
> `ConstraintRetireSuggestionRepository.review()` now updates only `pending`
> suggestions and returns `False` for already reviewed rows, so retire-review
> artifacts can no longer be status-flipped after action. DB-backed proof now
> covers the no-op repeat-review path. The limitation remains open because this
> hardens the manual review control; it does not add automatic retirement or the
> full verifier-driven controlling loop.
>
> **2026-08-09 update (authority + readiness):** Accepted outcomes that claim
> `resolved_constraint_ids` must now also supply `accepted_hypothesis_id`, so
> durable retire-review artifacts cannot be created without authoritative
> accepted-hypothesis provenance. The retire-suggestion MCP surface now also
> exposes verifier-backed `retire_readiness` (`ready` for verifier `good`,
> `hold` for `unknown` / `missing`, `do_not_retire` for `bad`) to make operator
> action explicit, and `review_retire_suggestion(resolution="retired")` now
> fails closed unless that readiness is `ready`, so operators cannot retire a
> constraint through the MCP surface while verifier evidence is `hold` or
> `do_not_retire`. Queue reads now also expose a pending-only readiness summary
> plus explicit actionability counts (`actionable` / `judgment` / `blocked`)
> and a deterministic triage recommendation so operators can see how much
> retire backlog is actionable without inspecting every row or inferring the
> next step by hand. Queue reads now also surface a `workflow_budget_summary`
> with explicit target pending-age / review-latency thresholds, a
> `within_budget` flag, and over-budget reasons so the operator workflow budget
> and decision latency target are machine-visible instead of only implied by
> queue-health thresholds. The
> limitation still remains open because these changes improve operator-safe
> control and auditability; they do not implement automatic retirement or the
> full verifier-driven controlling loop.
>
> **2026-08-09 update (candidate promotion readiness):** The
> constraint-candidate MCP surface now also exposes verifier-backed
> `promotion_readiness` (`ready` for verifier `bad`, `hold` for `unknown` /
> `missing`, `do_not_promote` for verifier `good`). Candidate promotion now
> fails closed on explicit contrary verifier evidence
> (`review_constraint_candidate(resolution="promoted")` returns `blocked` for
> `do_not_promote`) while still leaving `hold` as an operator judgment state.
> Queue reads now also expose a pending-only readiness summary plus explicit
> actionability counts (`actionable` / `judgment` / `blocked`), a
> deterministic triage recommendation, and a `workflow_budget_summary` with
> explicit target pending-age / review-latency thresholds, a `within_budget`
> flag, and over-budget reasons so operators can see actionable promotion
> backlog and budget health directly instead of inferring them from per-row
> payloads.
> The limitation remains open because this is still manual control, not a fully
> automatic verifier-driven write-back loop.

---

## L13 — Harvester incremental cursor is global, not per-repo — multi-repo needs DB isolation

**Location:** `src/chips/harvester/storage.py` — `PostgresHarvesterStore.latest_ingested_sha()`
**Behavior:** The since-pointer is `SELECT sha FROM cortex_git_commits ORDER BY committed_at
DESC LIMIT 1` — no repo or `tenant_id` filter. `cortex_git_commits` has a `tenant_id` column
but the harvest path (`HarvesterDaemon.run_once` → `GitIngestion` → `MemoryRepository.insert`)
never sets it. So two repos harvested into the same database share one incremental cursor:
repo B's `run_once` reads repo A's newest SHA, passes it to `GitReader.commits_since` (where it
is not a valid ref in B), and the incremental math is corrupted.
**When it becomes a defect:** The moment more than one repo is harvested into a single database.
**Workaround in use (2026-07-16):** one dedicated database per repo in `chips-prod-postgres`
(`chips_backend`, `chips_chat`, `chips_staec`, `chips_bproxy`), driven by
`scripts/ops/harvest-in-wsl-docker.sh`. Each database has exactly one repo, so the global cursor
is correct within it.
**Follow-up:** Thread `tenant_id` (one per repo) through the harvest write path and scope
`latest_ingested_sha()` (and the retrieval-side reads) by it, so a single database can hold many
repos. Then collapse the per-repo databases into one multi-tenant store.

---

## L14 — Harvester health now exposes truth freshness and heartbeat-based liveness, but still cannot independently prove OS-level daemon presence

**Location:** `src/chips/harvester/storage.py`, `src/chips/harvester/health.py`,
`src/chips/mcp/tools/health.py`, `src/chips/mcp/modules/health.py`,
`src/chips/harvester/status_repository.py`, `src/chips/harvester/recovery_controller.py`
**Behavior:** CHIPS can now report whether any harvester truth has been ingested, the latest
ingested SHA, freshness derived from the latest ingested commit timestamp in
`cortex_git_commits`, persisted run-state-based `live` / `stale` / `degraded` / `replaying` /
`blocked` state derived from recorded harvester status (`last_run_result`, `updated_at`,
`poll_interval_seconds`, `consecutive_failures`, `last_error`), and deterministic operator
recovery hints (`operator_action`, `recoverability_status`). This closes the blind spot where
operators had to infer all harvester state from logs or direct SQL. However, the surface is
still intentionally honest: this is liveness/state inferred from persisted run-state evidence,
not independent OS-level proof that the daemon process is currently present or full proof that
replay/rebuild has completed correctly.
**When it becomes a defect:** The first workflow that treats the harvester-health MCP response
as equivalent to independent process truth for high-risk automation or alert suppression.
**Follow-up:** If launch or operations require stronger guarantees than persisted heartbeat
recency provides, add an independent presence signal or supervisor-integrated heartbeat rather
than further stretching inference from the current table. The richer `replaying` / `blocked`
states are now representable in persisted run state and surfaced by health when present, but a
bounded replay controller only acts when invoked; CHIPS still has no always-on scheduler or
independent process-presence signal. Expired owned leases are now fenced to `blocked` rather
than silently remaining active, and resume remains an explicit operator action.

## L15 — Forward evaluator can overwrite a persisted brief's file selection with task-supplied paths

**Location:** `src/chips/evaluation/forward_baseline_compiler.py` (`compile_forward_brief_in_baseline`),
`src/chips/compiler/brief_snapshot_repository.py` (`replace_evaluator_snapshot`),
`src/chips/evaluation/forward.py` (`ForwardTask.source_paths`),
`src/chips/evaluation/forward_live_brief_resolver.py` (live MCP resolver)
**Status:** MITIGATED 2026-11-30 — `ForwardTask` now rejects any source path the task text does not
name verbatim, and the live resolver no longer requires the brief's file selection to equal the
task's paths. RESOLVED 2026-11-30 (E2): the evaluator no longer rewrites `cortex_briefs`; it records
an append-only derived row in `cortex_evaluator_brief_snapshots` (migration 037) that may differ from
the compiled brief only in `file_selection`, via `chips.evaluation.evaluator_snapshots`.
**Behavior:** When a `ForwardTask` carries `source_paths`, the evaluator replaces the compiled brief's
file selection with those paths and rewrites the persisted snapshot. Nothing checks where the paths
came from. If a task author derives them from the accepted patch, the CHIPS arm is handed the answer,
and the persisted brief is no longer what the compiler produced.
**When it becomes a defect:** Any held-out efficacy evaluation. Calibration screens on already-seen
tasks are unaffected because they are not efficacy evidence.
**Follow-up:** Before the pre-registered held-out evaluation (owner ruling D2, 2026-11-30): refuse
`source_paths` that overlap the evaluation-truth changed paths, or drop the override for held-out runs,
with a RED test that a leaked path is rejected.

## L16 — Memory learning consumes nothing until CHIPS attests a verification result

**Location:** `src/chips/compiler/learning.py` (`recompute`), `src/chips/compiler/verification.py`
(`is_chips_attested`, `without_attestation`), `src/chips/mcp/modules/feedback.py`
(`submit_verification_result`)
**Status:** ACCEPTED 2026-11-30 (owner ruling: agent-claimed verification must not feed learning).
**Behavior:** `recompute` reinforces memories only from accepted results carrying
`execution_metadata.attested_by = chips-verifier`. The only entry point that records verification
results today is the MCP tool, where the client chooses each check's status, so it strips that marker.
No CHIPS-side producer sets it yet, so `cortex_memory_feedback_scores` stays empty and retrieval runs
without learned adjustments. Rows recorded before 2026-11-30 carry no marker and are ignored too.
**When it becomes a defect:** When learned adjustments are expected to change retrieval. Building the
attested producer (status derived server-side from captured test/finding artifacts) is reward
consumption, so it waits on the execution-ledger row for the Phase-3 verifier.

## L17 — Served excerpt selection uses task-tuned heuristics (A1)

**Location:** `src/chips/compiler/agent_brief.py` (`_focused_git_span`, `_selected_evidence`)
**Status:** OPEN — scheduled for replacement by the contract-v0.2 pointer format (3d/3e).
**Behavior:** For structural evidence longer than 1,200 characters, the agent projection picks a
10-line excerpt by scoring `if` branches and calls against task words, with hand-picked stop lists
("source", "tenant", "brief", …) and word stemming tuned on the September evaluation tasks. Every
excerpt is still an exact, Git-proved span; the risk is that it shows the wrong part of a function.
**When it becomes a defect:** Any held-out evaluation. Heuristics tuned on the calibration tasks can
favour those tasks. The held-out run must not start until A1 is replaced (2026-11-30 plan).

## L18 — Verifier test commands run with the evaluator's environment, and a timeout kills one process

**Location:** `src/chips/verifier/test_execution.py` (`execute_test_command`),
`src/chips/evaluation/forward_verifier.py` (`_worktree_runner`)
**Status:** ACCEPTED 2026-12-02 (review finding V12). **Half resolved:** the timeout half is fixed
by `src/chips/process_tree.py` (`run_killing_tree`); the environment half is still open.
**Behavior:** `execute_verification_plan` refuses to run test commands without an explicit runner,
and the only runner in `src` (`_worktree_runner`) forbids a shell, fixes `cwd` to the candidate
worktree, pins `PYTHONPATH` to its `src`, and strips the evaluator-only database keys. Everything else
in the evaluator's environment (credentials, `HOME`, tool config) is inherited by the candidate's
tests: the strip list is a denylist, not an allowlist.
Resolved: test commands, Pyrefly checks and the forward verifier's default runner now go through
`run_killing_tree`, which starts the command in its own process group (POSIX) and kills the whole
tree on timeout or abort (`taskkill /T` on Windows), so a grandchild no longer outlives the timeout.
The enrichment analyzers (architecture, clones, graphify, pyrefly, security, semble, semgrep) use the
same kill. A kill that fails is logged, the direct child is killed instead, and the caller still sees
the command's own `TimeoutExpired` or abort.
The forward-evaluation runners default to the same kill: `forward_baseline_compiler.py` (15 min),
`forward_baseline_harvester.py` (2 h) and `forward_mutations.py` (no timeout, so only on an abort).
Lost output on Windows: if a process outside the killed tree still holds the output pipes after the
kill, the final 10 s read times out and the partial output is lost. CPython's Windows reader threads
keep it until the pipe closes, so `TimeoutExpired` carries none. The timeout itself is still reported.
Windows gap: `taskkill /T` walks the tree from the live child, so when the child has already exited,
its grandchildren are orphaned and not killed (the `poll()` check skips the kill entirely). POSIX
kills the group even after the leader exits. A grandchild still being created while `taskkill`
walks the tree may also escape. `test_timeout_leaves_no_grandchild_running` once failed its
"grandchild outlived the timeout kill" assertion in a full Windows run under load (2026-12-14),
with a 3 s timeout, and passed four reruns. The cause is not proven: that race and a `taskkill` that
failed or timed out (after which only the direct child is killed) looked the same. A `taskkill` that
fails, times out or exits non-zero is now logged (non-zero can also mean the child had just exited
by itself), and a failing test prints that log. The tests now leave
the grandchild running well before the kill. L23 tracks the Job Object fix.
**When it becomes a defect:** When a verifier runs tests from code CHIPS does not trust (an agent's
patch in a held-out run) with real credentials in the evaluator's environment.
**Follow-up:** Build the child environment from an allowlist, validated by one real forward-pilot
run.

## L19 — "Shadow gate" names predate the A0 vocabulary

**Location:** `src/chips/verifier/shadow_gate_metrics.py`, `src/chips/verifier/shadow_gate_review_repository.py`,
`src/chips/ops/measure_shadow_gate.py`, `src/chips/ops/record_shadow_gate_review.py`, migrations 032–033
(`cortex_shadow_gate_reviews`)
**Status:** ACCEPTED 2026-12-02 (review finding V13) — naming only.
**Behavior:** These modules measure and record human review of the shadow verifier's advisory labels.
Nothing in them gates anything. A0 reserves "the gate" for Signoff, which does not exist yet, so the
names suggest an enforcement point that is not there.
**When it becomes a defect:** When Signoff is built, or when a reader takes these names as evidence
that a gate exists. Rename before then (for example `shadow_verifier_review`); the table rename needs
its own migration.

## L20 — Migration nits from the September range

**Location:** `migrations/versions/035_add_raw_git_repository_scope.py`; the append-only triggers in
`025_add_verification_lifecycle_events.py`, `026_add_constraint_supersession_audit.py`,
`028_add_learning_replay_events.py`, `029_add_verification_artifacts.py`,
`037_add_evaluator_brief_snapshots.py`
**Status:** ACCEPTED 2026-12-02 (review finding H10). 017's stale `Revises:` docstring line is fixed
(2026-12-13). Owner ruling 2026-12-13: no TRUNCATE trigger (see below).
**Behavior:** 035 builds its index on `cortex_git_commits` without `CONCURRENTLY`, so it locks writes
to the table while it builds; an applied migration is not edited, so this stays. Five tables are
append-only by trigger (`cortex_verification_lifecycle_events`, `cortex_constraint_supersessions`,
`cortex_learning_replay_events`, `cortex_verification_artifacts`, `cortex_evaluator_brief_snapshots`):
each trigger fires `BEFORE UPDATE OR DELETE`, and a `TRUNCATE` skips row triggers, so it empties them.
A `BEFORE TRUNCATE` trigger is deliberately not added: the test harness (`tests/conftest.py`,
`_clear_cortex_test_data`) truncates every `cortex_*` table between tests, and a session setting that let it through would be
open to anyone with `TRUNCATE` rights as well.
**When it becomes a defect:** 035 — applying it to a large, live `cortex_git_commits` while the harvester
writes. The triggers — when these tables are relied on as audit evidence against an operator with
`TRUNCATE` rights.
**Follow-up:** the defence is database privileges, not a trigger: the production application role
gets no `TRUNCATE` on the five tables (`REVOKE TRUNCATE ... FROM <app role>`). The test role keeps it.

## L21 — Incremental snapshots can differ from a rebuild when commits arrive out of date order

**Location:** `src/chips/harvester/ingestion.py` (`_fold_cochange_and_file_signals`,
`rebuild_derived_from_truth`), `src/chips/harvester/daemon.py` (`run_once` paging)
**Status:** ACCEPTED 2026-12-04 (review finding R2) — measured by a strict-xfail test,
`tests/harvester/test_git_ingestion.py::test_rebuild_matches_incremental_when_a_later_dated_batch_is_ingested_first`.
**Behavior:** each ingested batch folds its commits in `(committed_at, sha)` order, and a rebuild
folds all of truth in that order. A run's pages are cut in topological order, and separate polls
also ingest in arrival order. So a commit dated later than one ingested after it (a side branch,
a rebased or skewed-clock commit) is folded first incrementally but second in a rebuild, and the
per-commit `cortex_file_signal_snapshots` of the commits in between differ. Final
`cortex_file_signals` values usually agree; the as-of-commit snapshots do not.
**When it becomes a defect:** when a snapshot is used as evidence for a specific commit (a
verifier or reward input reading `basis_sha` snapshots), or when "rebuild equals incremental" is
asserted on real history with skewed dates.
**Follow-up:** record an ingestion sequence in truth (`ingested_seq`, needs a migration) and fold
both paths in that order.

## L22 — Replay does not rebuild memories for commits already in truth

**Location:** `src/chips/harvester/daemon.py` (`_process_commits`, `replay_range`)
**Status:** ACCEPTED 2026-12-04 (review findings R5, N2).
**Behavior:** a memory is written only for a commit new to truth, because truth and its memory
are written in one transaction on the daemon's connection. Replaying a range therefore writes no
memory for commits already ingested. Replay cannot regenerate memories after a memory-table
wipe, an archive, or an embedding-model change.
**When it becomes a defect:** when a `HarvesterDaemon` is given a `harvester_store` on a different
connection (truth can then commit without its memory, and no later run writes it), or when an
operator needs to re-embed history.
**Follow-up:** a separate, explicit re-embed path keyed on sha (idempotent memory writes), rather
than overloading replay.

## L23 — An agent abort after the agent was reaped can leave its grandchildren running

**Location:** `src/chips/evaluation/codex_exec_runner.py` (`_run_codex_process`),
`src/chips/process_tree.py` (`kill_process_tree`, `run_killing_tree`)
**Status:** ACCEPTED 2026-12-04 (review finding R6).
**Behavior:** the tree kill runs only while the agent process is unreaped, because after a reap
its pid (and POSIX group id) can name another process. If the agent exits and is reaped during the
abort (for example Python's interrupt handling waits for it), a grandchild that outlived it keeps
running. On Windows `taskkill /T` can no longer find it once its parent is gone.
**When it becomes a defect:** a held-out run aborted by Ctrl-C while a long-lived agent grandchild
is still editing the arm worktree.
**Follow-up:** a Windows Job Object with kill-on-close around the agent, and on POSIX a kill of the
recorded group id while any group member lives.
