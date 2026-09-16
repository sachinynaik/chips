# Autonomous Execution Protocol

## Purpose

This protocol authorizes CHIPS implementation work to proceed in bounded,
reviewable slices without waiting for approval at each ordinary engineering
decision. It supplements the launch-readiness plan; it does not replace its
launch gates, authority hierarchy, or purity boundary.

## Operating Rules

1. Work from the launch-readiness plan, execution board, and implementation
   tracking documents in that order.
2. Use a small, single-purpose slice: one behavior, one test area, one
   migration at most, and no unrelated cleanup.
3. Follow TDD/RGR: state the acceptance criteria, add or update the focused
   test first, implement the minimum behavior, then run the narrowest safe
   verification available.
4. Never claim tests passed unless they were actually run in the current
   environment. When execution is unavailable, record the exact unverified
   scope and continue only with static-safe work.
5. Record material decisions, deferred assumptions, and unavailable
   prerequisites in the relevant plan/decision log and Serena memory when the
   integration is available.
6. Preserve existing user changes and unrelated working-tree changes. Never
   reset, discard, or rewrite history without explicit instruction.

## Pre-Authorized Work

The following work may proceed without per-slice approval when it is
reversible, scoped, and consistent with the authority documents.

### Compiler And Retrieval

- Deterministic ranking, normalization, token-budget, provenance, and
  serialization fixes.
- Tests for evidence IDs, hypothesis validation, policy/constraint precedence,
  and compression purity.
- Additive improvements to source-health diagnostics and graceful-degradation
  reporting.

### Harvester And Signals

- Idempotent ingestion, cursor safety, status transitions, replay metadata,
  rebuildability proofs, and read-only signal calculation.
- Tests that preserve the truth-versus-derived boundary: raw commit data is
  durable input; corpus, co-change, signal, score, and assay tables are
  rebuildable projections.
- Generated-code tagging and computation-time exclusion, never destructive
  ingestion-time omission.

### Reliability And Operations

- Unit and integration tests, test-fixture cleanup, timeout bounds,
  deterministic error handling, health payload schemas, telemetry error
  annotations, and operator runbooks.
- Additive, read-only metrics and trace fields that do not add a required
  always-on service.
- Launch-manifest and readiness-board accuracy updates that distinguish
  implemented, unverified, blocked, and target-only work.

### Security Hardening Within Existing Boundaries

- Tests enforcing declared tenant-boundary behavior on existing public tools.
- Centralization and consistency fixes that do not change the authentication
  model, external identity provider, or tenant data model.
- Fail-closed validation for malformed internal inputs, unknown IDs, dangling
  evidence pointers, and unsafe state transitions.

## Mandatory Stop And Escalate Conditions

Stop before implementation and ask for direction when a change would:

1. Add, replace, or operate an external service, database, model provider,
   identity provider, queue, dashboard platform, or paid dependency.
2. Change public MCP request/response semantics incompatibly, remove an
   existing field, or change an evidence/policy ID format.
3. Change tenant identity semantics, authorization architecture, encryption,
   secrets handling, or database isolation policy.
4. Delete or irreversibly transform durable data, run destructive migrations,
   alter retention, or make a derived store a source of truth.
5. Introduce online learning, autonomous policy/constraint promotion, an LLM
   judge in a decision path, or a gate that can block user work.
6. Activate deferred target architecture: Dolt, Oxigraph, Qdrant, federation,
   Refinery, admission-time gates, external/demo surfaces, or multi-repo
   operation without their named trigger artifacts.
7. Require a choice between materially different product outcomes rather than
   an ordinary implementation detail.

## Verification Escalation

### When The Environment Is Stable

- Run focused tests after each slice.
- Run the affected integration/migration tests for persistence or MCP changes.
- Run the full suite before a commit that crosses subsystem boundaries.
- Treat flaky failures as defects in the harness or code; do not retry until
  green and call the result verified.

### When Execution Is Restricted Or Unstable

- Do not launch terminals, Docker, databases, services, migrations, or tests.
- Limit work to static-safe changes: isolated pure functions, test definitions,
  documentation, manifests, and code review.
- Mark each change `unverified-runtime` in the execution board.
- Do not commit, push, or describe a slice as green until the requested
  verification has run successfully.

## Default Decision Rules

- Prefer a pure function and explicit input/output contract over a new service.
- Prefer Postgres/pgvector and existing stores until a trigger-gated migration
  is justified by an implemented consumer.
- Preserve raw facts; apply labels, filters, compression, and scoring at query
  or projection time wherever recoverability matters.
- Treat compressed content as agent-facing projection only. Gates, assays,
  audit, replay, and evaluation must resolve lossless source artifacts at
  point of use and fail closed on dereference failure.
- Prefer additive migrations and compatibility reads. Do not edit applied
  migrations.
- Make unknown or partial data explicit. A gap remains a gap; no synthetic
  confidence or inferred evidence may become truth-grade input.

## Independent Work Queue

The following are the default autonomous sequence. Each item remains subject
to the stop conditions above.

1. Complete static-safe tenant-boundary and public-tool contract tests.
2. Complete harvester lifecycle state contracts, replay metadata, and
   rebuildability tests without introducing an automatic replay controller.
3. Harden compiler fallback/error payloads and verify evidence/constraint
   provenance survives serialization and compression.
4. Reconcile launch-surface manifest, execution board, and known limitations
   with actual code state.
5. When execution is stable, repair the test/migration harness before adding
   more persistence-dependent features.
6. After harness proof, complete focused migration/repository/MCP verification
   for the already-built launch-readiness slices.
7. Continue gated launch programs only when their named prerequisite artifact
   exists and passes its promotion test.

## Reporting Cadence

After every completed slice, report:

- behavior changed and affected files;
- tests added and tests actually executed;
- verification result or precise reason it is pending;
- decisions made under this protocol;
- new risks, blockers, or escalation items;
- the next pre-authorized slice.

After every three slices, update the execution board and perform an
adversarial scope and purity review before continuing.
