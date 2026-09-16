# Deferred Capability Trigger Log

## Purpose

This is the authoritative evidence register for deferred usefulness-program
capabilities. A capability does not become active because its design is
appealing, its tooling is available, or an implementation is easy. It becomes
active only when its named trigger has a dated, source-linked entry and the
specified spike gate can be run against a real consumer.

## Recording Rules

- Each entry must link a durable incident, outcome, assay, or measured query.
- A request for a capability is not trigger evidence by itself.
- Record a missing capability as `observed`, not `activated`.
- A trigger is satisfied only when the evidence proves the existing
  Postgres/structural/single-repository path cannot serve the requirement
  cleanly.
- Spike results record retain, adopt, or defer. No result is assumed from a
  tool's benchmark or popularity.

## Dolt: Versioned Harvester Truth

| Field | Current value |
| --- | --- |
| Status | `deferred` |
| Trigger | A load-bearing point-in-time assay, delta-signature, or branch-and-compare requirement that the Postgres harvester boundary cannot serve cleanly. |
| Observed evidence | None. Rebuildability and transaction-atomic derived projection work remain the current substrate. |
| Required spike proof | Replay representative raw history; prove identity/rebuild equivalence; compare point-in-time reconstruction or branch-and-compare for the actual consumer. |
| Decision | Not eligible. Do not create Postgres pseudo-branches or versioning APIs; record those needs here instead. |

## Graph And Refinery

| Field | Current value |
| --- | --- |
| Status | `deferred` |
| Trigger | Two confirmed incidents where ranked retrieval plus structural paths cannot reconstruct the causal code/rule/workflow path within the evidence budget. |
| Observed evidence | None. Existing structural retrieval and evidence bundles remain the baseline. |
| Required spike proof | Assemble ephemeral incident subgraphs from existing truth and compare retrieval/verification outcome against baseline. |
| Decision | Not eligible. No persistent graph projection or Refinery service. |

## Federation

| Field | Current value |
| --- | --- |
| Status | `deferred` |
| Trigger | Two independently proven repositories require one approved cross-repository query that explicit export/import cannot serve. |
| Observed evidence | None. The usefulness program remains single-repository. |
| Required spike proof | Read-only federated query with provenance, deletion/rebuild semantics, and measured benefit over export/import. |
| Decision | Not eligible. No shared memory, policy, or raw history. |

## Production Gating

| Field | Current value |
| --- | --- |
| Status | `shadow_only` |
| Trigger | Deterministic verifier outcomes, human-approved regression prevention, and measured false-positive/false-negative rates from sufficient outcome data. |
| Observed evidence | On 2026-09-16, the disposable PostgreSQL 17 + pgvector runtime proved observed test-execution artifact capture, append-only accepted lifecycle persistence, bad-verifier candidate promotion through explicit human review, and later matching-brief constraint injection. Shadow labels and review persistence remain runtime-unpopulated for false-positive/false-negative measurement, and reviewer identity is still unauthenticated. |
| Required spike proof | One reversible high-assurance shadow gate with verifier freshness, override audit, rollback, and error-budget evidence. |
| Decision | Not eligible. No user workflow may be blocked. |

## Entry Template

```text
date:
capability:
status: observed | trigger_satisfied | spike_running | retained | adopted | deferred
source_artifact_ids:
incident_or_outcome:
baseline_failure:
why_existing_path_is_insufficient:
next_spike_measurement:
decision:
```
