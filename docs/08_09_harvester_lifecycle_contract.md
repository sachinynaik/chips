# Harvester Lifecycle Contract

## Purpose

This is the implementation contract for one repository harvester. It governs
the persisted row in `cortex_harvester_status` and the replay checkpoint rows
in `cortex_harvester_replay_checkpoints`. Raw commits remain the source of
truth; run state and checkpoints are operational projections.

It does not claim that a persisted heartbeat independently proves that an OS
process exists. Health reports that boundary explicitly.

## States And Legal Transitions

`idle` is represented by no status row or a null `last_run_result`.

| From | To | Actor | Guard | Persisted evidence |
| --- | --- | --- | --- | --- |
| `idle`, `succeeded`, `failed` | `running` | normal harvester daemon | no active or blocked lease | new `active_run_id`, `last_started_at`, heartbeat |
| `failed` | `replaying` | bounded recovery controller | recovery policy permits retry and backoff elapsed | new fenced `active_run_id`, heartbeat, replay checkpoint |
| `blocked` | `replaying` | explicit operator resume | immutable replay range supplied | new fenced `active_run_id`, heartbeat, replay checkpoint |
| `running`, `replaying` | `succeeded` | owning daemon/controller | `active_run_id` still matches | terminal timestamp, cleared owner/error, zero failures |
| `running`, `replaying` | `failed` | owning daemon/controller | `active_run_id` still matches | terminal timestamp, incremented failures, error |
| `failed` | `blocked` | recovery controller | retry budget exhausted | terminal reason and manual-repair state |
| `running`, `replaying` | `blocked` | recovery controller | owner matches and heartbeat is expired or absent | fenced stale lease, terminal reason, no owner |
| `running`, `replaying` | `blocked` | recovery controller | replay checkpoint persistence/finalization fails | fenced owned lease and checkpoint failure reason |

No transition may overwrite a fresh owner. Conditional status updates require
the active `run_id`; stale fencing also requires the persisted heartbeat to be
missing or no newer than the controller's `stale_before` cutoff.

## Required Evidence

The status projection records `last_started_at`, `last_finished_at`,
`last_succeeded_at`, `last_failed_at`, `last_heartbeat_at`,
`consecutive_failures`, `last_error`, `last_run_result`, `active_run_id`, and
the configured polling interval. The current code has a system actor boundary:
normal daemon, recovery controller, or explicit operator resume. It does not
persist a human principal because authentication is outside the usefulness
goal.

Each replay checkpoint separately records the immutable Git range, attempt
number, terminal checkpoint status, failure reason, and remediation. A
replay checkpoint and its owned `replaying` lease transition to `succeeded`
atomically in one database transaction. If either conditional update loses its
owner or fails, the transaction rolls back; the controller never attempts to
rewrite a terminal checkpoint as failed.

## Recovery Rules

- A failed run retries only within the configured failure budget and
  exponential-backoff window.
- A fresh `running` or `replaying` lease is never touched; recovery returns
  `wait`.
- An expired or heartbeat-less active lease is fenced to `blocked`; recovery
  returns `manual_repair` and performs no replay.
- A blocked state requires explicit `resume_blocked()` with an operator-supplied
  immutable range. There is no automatic reset.
- If a stale-fence conditional update loses the race, recovery raises rather
  than replaying against an uncertain owner.

## Health Projection

`describe_harvester_health` reports an expired active heartbeat as `stale` and
gives an actionable operator hint. The controller is the only path that turns
that stale observation into a persisted `blocked` state. A health read alone
does not mutate state.

## Verification Boundary

Unit tests cover transition selection, owner fencing, stale and missing
heartbeats, fence-race failure, bounded replay, checkpoint failure fencing,
and explicit blocked resume. Database-backed lifecycle and replay tests remain
required for the final runtime gate; without an explicitly configured database
backend they are collected and skipped rather than counted as proof.
