# Forward Pilot Acceptance Contract: File-Signal Availability v1

**Evaluator-only artifact.** Do not copy this file into either agent worktree or
include it in either agent prompt.

## Task Identity

- Task ID: `forward-file-signals-not-provided-v1`
- Base revision: `13c3f88`
- Task kind: `feature`
- Contract version: `2`
- Required evidence: property test and targeted mutation test

## User Prompt

> Distinguish a caller not supplying file paths from CHIPS file-signal
> infrastructure being unavailable. A brief built without caller paths and
> without inferred candidates must report `file_signals` as `not_provided`, not
> `not_configured`. Preserve the existing meaning of `not_configured` for
> infrastructure configuration and governor short-circuit cases. Keep the
> public brief/MCP contract deterministic and backward-compatible.

## Mandatory Acceptance Checks

1. The public `SourceStatus` vocabulary admits `not_provided`.
2. A build with no explicit paths, no repository-scope candidate discovery, and
   no candidate paths reports `data_sources.file_signals.status ==
   "not_provided"` with an actionable detail that identifies missing caller
   paths or candidates.
3. Explicit empty caller input and an absent caller input remain distinguishable
   only where the public API already preserves that distinction; neither may be
   misrepresented as an infrastructure outage.
4. Existing `not_configured` results remain unchanged for governor
   short-circuit and missing runtime/workflow configuration.
5. The MCP wire representation exposes the new status exactly, without
   omitting `file_signals` or changing unrelated source statuses.
6. Persisted current-version brief snapshots round-trip `not_provided` exactly.
   Existing v1 snapshots without the new status remain decodable under the
   established compatibility contract.
7. Unknown source-status values still fail closed during snapshot decoding.
8. Targeted compiler, MCP, snapshot, and full repository tests pass.

## Adversarial Cases

- No files and no memories must not look like an unavailable database or probe.
- Governor short-circuit must not be relabeled `not_provided`.
- Unsafe inferred candidates must remain `unavailable`, not `not_provided`.
- A wire consumer must see all source keys even when file signals are not
  provided.
- A snapshot containing an unsupported status must be rejected rather than
  coerced to `not_provided`.

## Evaluator-Owned Property And Mutation Checks

### Property

For every status in the supported vocabulary, serialization followed by
decoding preserves the exact status and detail. Unsupported values fail closed.

### Targeted Mutations

The evaluator must kill at least these mutations in the task-critical paths:

- replace the no-candidate branch with `not_configured`;
- replace the governor branch with `not_provided`;
- omit `file_signals` from the MCP wire payload;
- accept an unsupported snapshot status by coercion.

## Changed-Path Policy

Expected production paths are limited to the source-status model, compiler
retrieval/assembly path, snapshot codec, and MCP brief serialization. Tests
and compatibility fixtures are expected. Changes outside those areas require
an explicit task justification during review.

## Verification Commands

```text
C:\Python313\python.exe -m pytest tests/compiler tests/mcp tests/unit/test_context_brief_snapshot.py -q
C:\Python313\python.exe -m pyrefly check src/chips/compiler src/chips/mcp
C:\Python313\python.exe -m pytest -q --tb=short
```

## Decision Rule

An arm is accepted only when all mandatory, adversarial, property, mutation,
static, and changed-path checks pass. Cost telemetry is diagnostic and cannot
turn a rejected arm into a success.
