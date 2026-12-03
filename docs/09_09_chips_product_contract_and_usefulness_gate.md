# CHIPS Product Contract And Usefulness Gate

## Product Goal

CHIPS Cortex turns a concise engineering task into the smallest evidence-grounded
brief that lets a coding agent make and verify the right change with less search,
less irrelevant context, and fewer regressions than the agent operating from the
task alone. It is a context compiler and learning sidecar, not another coding
agent and not a generic summarizer.

## Operating Workflow

1. An operator provides a crisp task source: GitHub issue, bug report, feature
   requirement, failing test, incident reference, or explicit change request.
2. CHIPS resolves the task scope, static policy, learned anti-regression
   constraints, relevant repository structure, diffs, memories, and runtime
   evidence when available.
3. CHIPS ranks and compiles those signals into a bounded `ContextBrief`:
   non-negotiable constraints first, then cited evidence, likely files and
   symbols, relevant tests, and any competing hypotheses. Compression may make
   the agent-facing projection smaller, but audit and verification always use
   the lossless source artifacts.
4. A coding agent consumes the brief, investigates or edits the repository, and
   submits its outcome, cited evidence, and verification results.
5. The verifier records whether the change passed the selected checks and
   whether a regression or rejected hypothesis occurred. Only verified outcomes
   can reinforce retrieval choices or propose a human-reviewed constraint.

The coding agent remains free to investigate beyond the brief. CHIPS must make
that exploration narrower and more evidence-based, not claim omniscience.

## What Counts As Usefulness

A model reranking two hand-written passages only proves an installed dependency.
It is not usefulness evidence. CHIPS is useful only if it improves real task
execution against a defined baseline.

The first usefulness gate is a replayable historical-task evaluation on CHIPS
itself or another single repository:

- Build a corpus from tasks that existed before their accepted fixes: issue or
  bug text, commit linkage, changed paths, relevant tests, and regression or
  revert evidence when present.
- Freeze the task text and repository revision available before each fix. The
  accepted patch is evaluation truth, never retrieval input.
- Compare a coding-agent baseline using the task alone with the same agent using
  the CHIPS brief. Hold model, prompt class, repository revision, and permitted
  tools constant.
- Measure file and symbol recall against the accepted patch, relevant-test
  recall, brief token cost, agent search/tool activity, verification pass rate,
  accepted-task completion rate, and post-change regression evidence.
- Segment results by task type and difficulty. Averages must not hide that CHIPS
  helps trivial tasks while hurting cross-cutting bugs.
- Pre-register the corpus, metric definitions, and promotion thresholds before
  running the comparison. Failed or neutral results are first-class evidence and
  must change the roadmap rather than be rationalized away.

## Immediate Decision Rule

Do not advance optional learning, gating, graph, federation, or presentation
work merely because its local tests pass. The next product-facing milestone is a
replay harness and an initial real-task corpus that can answer whether compiled
briefs improve coding outcomes. FlashRank remains a replaceable retrieval
component whose value is judged only by that evaluation.

## Current Pilot Corpus

`data/evaluation/chips_pilot_tasks.jsonl` is a three-task CHIPS smoke corpus
backed by merged PRs 3, 5, and 11. Each record has an exact pre-fix revision,
accepted revision, and base-to-merge changed paths. Its raw PR sources and the
separate provenance review are retained beside it in
`chips_pr_source_snapshots.jsonl` and `chips_pr_source_reviews.jsonl`.
`chips_pilot_manifest.json` registers the canonical task IDs and SHA-256
fingerprint of the full corpus definition. Replay must verify this manifest
before using the pilot; task ordering is non-semantic, but any content change
requires an explicit manifest update and review.

Register a new corpus with
`python scripts/register_replay_corpus.py <corpus.jsonl> <manifest.json>`.
The command refuses to overwrite an existing manifest, requiring an explicit
reviewable replacement rather than mutating evaluation registration in place.

The corpus is intentionally small and heterogeneous (two CI incidents and one
harvester backfill bug). It is suitable for exercising the replay machinery and
finding leakage or integration defects; it is not sufficient to claim a
retrieval, completion, or regression-prevention improvement. Any promotion
decision requires a larger pre-registered corpus and paired coding-agent runs
from identical pre-fix revisions.

## Replay Execution Status

The replay executor provisions an isolated detached Git worktree at a task's
pre-fix revision and ensures its removal on both success and compiler failure.
It passes the compiler only the pre-fix task input; accepted revision, changed
paths, and expected tests remain available only to the post-compile evaluator.
The real detached-worktree lifecycle was smoke-tested against PR 11's base SHA.

The paired-run executor uses two independently provisioned worktrees. The
baseline agent receives the task and no brief; the CHIPS arm receives the same
task plus the compiled brief. Each arm must report observed changed paths,
executed tests, elapsed time, tool calls, completion, and verifier result.
The evaluator derives recall from the held-out accepted change and never accepts
agent self-confidence as an outcome metric. The agent runner reports only
execution facts; a separate verifier callback, executed inside the detached
worktree, supplies the deterministic `VerificationResult` and executed-test
evidence. Every executed test is repository-relative and must reference an
artifact ID carried by a deterministic `test` check. Its pass bit is derived
only from accepted verifier checks with lossless source-artifact IDs, never
supplied by the agent as a boolean claim.
Changed paths are likewise not an agent field: replay observes tracked changes
against `HEAD` plus untracked files before verifier execution and cleanup, then
uses the deterministic union for file recall. This includes staged and newly
created agent edits.

No paired coding-agent result exists yet. The next runtime prerequisite is a
disposable database populated by harvesting each pre-fix worktree, so the
production compiler can retrieve only evidence that existed at that revision.
Until that is available, any brief produced from the current repository or a
current shared database is unsuitable for historical usefulness scoring.

`chips.evaluation.runtime.provision_pre_fix_evidence` now provides the
runtime orchestration seam for that prerequisite. It validates that the target
is a disposable task-scoped `chips_replay_...` Postgres database, applies the
existing Alembic migration path, and calls the existing harvester with an
explicit full-backfill limit. It has injected migration/daemon seams for tests;
no live database is created or modified until a caller supplies a valid target.
Before migration, it also performs a read-only freshness check and fails closed
when the target already contains `alembic_version` or a `cortex_` history
table. Replay never reuses a database that might contain post-fix or prior-run
evidence.

`chips.evaluation.execution.compile_with_builder` is the only supported bridge
from the replay executor to `BriefBuilder`. It roots structural reads in the
detached pre-fix worktree and disables live runtime/workflow probes. When a
high-level task has no caller-selected files, the compiler may seed candidate
paths only from semantically retrieved historical commit memories and the raw
Git paths associated with those commit sources. This is still pre-fix evidence;
accepted-change paths remain evaluator-only truth.

The bridge requires a `PreFixEvidence` record stamped by the task-scoped
provisioner and an evidence-bound builder factory. It rejects mismatched task,
pre-fix revision, or worktree before a builder is constructed. This prevents the
supported replay path from accidentally reusing an unscoped production builder;
the factory's live connection to its isolated target remains an operational
preflight requirement, not a claim made by unit tests.

A single `run_paired_replay` baseline-then-CHIPS run is diagnostic only: it can
show a candidate effect but cannot establish causality because runner warm state
may depend on arm order. `run_counterbalanced_replay` is a stronger diagnostic:
it runs both arm orders, requires distinct compiler, agent, and verifier
instances for every arm, records order, and reports mean deltas across the two
pairs. It detects callable reuse, but cannot prove that distinct wrappers do
not share a process, model cache, or database state. It is not usefulness
evidence until an arm-session factory creates and destroys independent external
runner and evidence-store state for every arm.

`run_isolated_counterbalanced_replay` is the executable boundary for that
requirement. It verifies each detached worktree is at the pre-fix revision
before session creation, passes the task-scoped evidence record into every arm
session, requires unique session and evidence-store IDs, and always invokes
session cleanup. The session factory remains the integration responsibility:
its IDs are attestations, so a real usefulness run must demonstrate that each
one maps to an independent external process and pre-fix evidence-store target.

The integrity boundary is tested, but no live replay is claimed until all of
the following are available for a pilot task: a disposable task-scoped
database, a completed pre-fix harvest, a configured embedder/compressor, and a
coding-agent runner that reports observed paths and verifier outcomes for both
arms. Those are operational inputs, not reasons to weaken the isolation rules.
