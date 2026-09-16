# Implicit File-Selection Provenance Design

## Status

Revised after adversarial design review. The pure and compiler-facing slices
are implemented with focused unit/property/static proof: `RepositoryScope`,
scoped raw-Git read/write and recovery paths, collision rejection, migration
`035`, shared `CHIPS_REPOSITORY_ID`/`CHIPS_TENANT_ID` configuration wiring
through the harvester, MCP bus, and legacy server, deterministic bounded
selection, lossless snapshot schema v2 with v1 fallback, and an explicit
shared MCP wire serializer. Selection provenance retains all supporting source
commits even after the path cap is reached. Non-empty caller path lists are
validated and deduplicated once before file-signal or structural retrieval;
`None` and an empty list retain inference behavior.

Snapshot v2 restoration applies the same path-admission predicate before
returning a brief, so corrupt persisted provenance cannot bypass the compile-
time boundary.

When every inferred raw-Git path is rejected by the admission boundary, the
file-signal source reports `unavailable` with the rejected-path count. It is
not collapsed into the normal no-files configuration state.

The migration schema proof is complete: on 2026-09-14 a fresh isolated WSL
pgvector database applied revisions `001` through `035`, and
`test_cortex_git_commits_has_repository_scope_columns_and_lookup_index`
passed. `RepositoryScope` remains optional for legacy local construction with
no identity configuration; those newly built briefs explicitly emit
`origin="unavailable"` rather than claiming inferred provenance. Broader
scoped raw-Git database behavior and the paired-agent evaluation remain
unproven.

Offline regression after the current implementation passed with `1792 passed,
194 skipped` on 2026-09-14. The skipped tests are explicit configured-runtime
capabilities, including database-backed proofs; this result does not promote
the migration or runtime gate.

## 1. Problem

`BriefBuilder` accepts an optional `files` argument. When no paths are supplied,
it currently derives candidate paths from the ordered semantic-memory results:

1. Read each retrieved memory's Git commit `source` in retrieval order.
2. Resolve the raw `files_changed` values for those commits.
3. Deduplicate paths in first-seen order and stop at the candidate cap.
4. Retrieve file signals and structural context for the selected paths.

This is useful for a high-level issue with no caller-selected files, but the
compiled brief does not say whether a path was supplied by the caller or
inferred, nor which commit evidence selected an inferred path. `retrieved.files`
also represents only file-signal records that were successfully returned, not
the complete selection decision.

The absence of that distinction creates three problems:

- An agent cannot audit why a path entered the brief.
- A replay cannot distinguish a caller's intentional scope from CHIPS inference.
- A tenant-scoped brief has no explicit proof that its inferred paths were
  resolved from raw Git records within the same tenant.

## 2. Goal And Boundaries

### Goal

Add a lossless, deterministic `file_selection` projection to every newly
compiled brief and its MCP response. It records the final selected paths, their
origin, and the raw Git commit IDs that justified inferred paths.

### In Scope

- Explicit versus inferred versus empty selection semantics.
- Ordered, capped inferred-path provenance.
- Tenant-scoped raw Git lookup for inferred paths.
- `ContextBrief`, persisted snapshot, snapshot restoration, and MCP wire
  serialization.
- Unit, database, property, and mutation-focused acceptance tests.

### Out Of Scope

- Changing semantic retrieval, ranking, reranking, compression, or the
  governor.
- Making file paths citable `EvidenceItem`s. The existing EvidenceBundle kinds
  intentionally exclude generic file signals.
- Showing unselected candidate paths, source commit messages, or source diff
  bodies in the agent-facing brief.
- A duplicate audit column on `cortex_briefs`. The canonical lossless
  `brief_snapshot` remains the persistence boundary for this projection. A
  separate harvester truth-identity migration is required before tenant or
  repository provenance can be claimed; see section 12.
- Cross-repository retrieval, graph traversal, generated-code policy, or a
  new agent-facing UI.

## 3. Contract

### 3.1 Canonical Model

Add immutable value objects conceptually equivalent to the following shape:

```python
FileSelectionOrigin = Literal[
    "explicit",       # non-empty caller-provided files
    "inferred",       # source commits from retrieved memories + raw Git truth
    "none",           # no caller paths and no admissible inferred path
    "unavailable",    # legacy persisted snapshot without this field
]

SelectedFile = {
    "path": str,
    "source_commit_ids": tuple[str, ...],
}

FileSelection = {
    "origin": FileSelectionOrigin,
    "repository_id": str | None,
    "candidate_limit": int | None,
    "items": tuple[SelectedFile, ...],
}
```

Rules:

- `explicit` items have an empty `source_commit_ids` tuple. CHIPS must not
  invent historical justification for a caller decision.
- `inferred` items have one or more commit IDs. Their IDs are raw Git records
  that were resolved inside the requesting tenant.
- `none` has no items and no candidate limit.
- `unavailable` exists only while decoding snapshots written before this
  feature. It has no items and is never emitted for a newly compiled brief.
- `candidate_limit` is the configured inference cap for `inferred`; it is
  `None` for every other origin.
- `repository_id` is the stable harvester identity of the repository whose raw
  Git history was queried. It is required for a newly emitted `inferred`
  selection and may be `None` only for legacy `unavailable` snapshots. It is
  not derived from a mutable local filesystem path, Git remote URL, or tenant
  display name.

The public wire shape is JSON with the same names, arrays in place of tuples,
and no omitted fields. The complete shape is stored in `brief_snapshot` and is
returned by `get_context_brief`.

### 3.2 Selection Semantics

The input contract preserves existing behavior:

| Caller value | Result |
| --- | --- |
| Non-empty `files` | `explicit`, preserving caller order after stable deduplication. |
| `None` or an empty list | Attempt inference, as the compiler does today. |
| No admissible inferred path | `none`. |

Inference remains relevance-preserving:

1. Take non-empty memory `source` IDs in first-seen semantic retrieval order.
2. Resolve each source against tenant-scoped raw Git commit records.
3. Visit each source's raw `files_changed` values in stored order.
4. Admit an eligible path once, retaining every encountered source ID that
   justifies the admitted path, and stop after the cap is reached.

The selection order is therefore the causal retrieval order, not alphabetical
order. The persisted `file_selection` is the immutable audit record of that
decision; recompilation against a changed corpus is not expected to recreate
the same result.

### 3.3 Path Admission

An inferred path is admitted only when it is a non-empty repository-relative
POSIX path. Absolute paths, backslashes, drive-qualified strings, and any path
with a `..` segment are rejected. Invalid raw historical values are omitted
from the inferred projection rather than normalized or repaired. Caller paths
use the same admission function, but invalid caller paths fail validation
rather than being silently dropped.

The implementation records an explicit source-status detail when any
candidate is rejected. If every raw candidate is unsafe, it emits an empty
`inferred` selection plus that error detail; it must not claim `none` because
it has silently discarded corrupt historical input.

### 3.4 Tenant Boundary

The harvester read protocol changes from:

```python
files_for_commit_sources(sources)
```

to a tenant-aware operation conceptually equivalent to:

```python
files_for_commit_sources(sources, tenant_id=tenant_id)
```

For a tenant-scoped build, the Postgres implementation must constrain raw Git
records to both the tenant and a stable repository identity. A source ID found
in a retrieved memory but absent from that exact raw-Git scope produces no
candidate path and no provenance claim. Single-tenant development behavior
remains available only through the existing explicit tenant-enforcement policy;
it must not weaken production filtering.

This is a truth-store prerequisite, not a SQL-only implementation detail. The
current raw Git table has a global commit-SHA key and nullable tenant values;
the existing harvester write and read paths do not establish a repository
identity. Section 12 defines the migration and backfill decision required
before this contract may assert tenant/repository provenance.

## 4. Data Flow

```text
task
  -> semantic memories (ordered, tenant-scoped)
  -> candidate_file_selection_from_memories(..., tenant_id, cap)
  -> FileSelection(origin="inferred", items=[path + raw source IDs])
  -> selected paths only
  -> file-signal and structural retrieval
  -> ContextBrief.file_selection
  -> lossless brief_snapshot + MCP wire response
```

For explicit paths, the middle inference step is skipped and the same
`FileSelection` object is constructed with empty source ID lists.

`file_selection` is deliberately separate from `RetrievedItems.files`:

- `file_selection.items` answers **what CHIPS chose and why**.
- `RetrievedItems.files` answers **which selected paths yielded file-signal
  records**.

This separation prevents a missing file-signal row from erasing the selection
audit trail.

## 5. Implementation Shape

Keep the change narrowly modular:

| Module | Responsibility |
| --- | --- |
| `compiler/models.py` | Typed `FileSelection` and selected-path value objects; `ContextBrief.file_selection`. |
| `compiler/file_selection.py` | Pure immutable selection objects, canonicalization, safe path admission, and provenance assembly. |
| `compiler/retrieval.py` | Thin adapter from retrieved memories and harvester raw-Git mappings to the selection module. |
| `harvester/storage.py` | Tenant-aware raw Git source lookup. |
| `compiler/builder.py` | Select once during retrieval; pass the selected paths downstream; attach the immutable result to the brief. |
| `compiler/brief_snapshot.py` | Canonical snapshot encode/decode, including legacy `unavailable` fallback. |
| `mcp/server.py` | Explicit `file_selection` wire serialization. |

`_Retrieval` carries the `FileSelection` and its canonical selected-path tuple
rather than recomputing either during assembly. Recomputing after file-signal
retrieval would risk an audit record that differs from the paths actually used.

No component may infer a selection from `retrieved.files` after the fact.
That would turn a partial downstream result into false provenance.

## 6. Persistence And Purity

`brief_snapshot` is the lossless audit artifact. The selection projection is
never compressed, summarized, or reconstructed from the agent-facing context.
Brief replay, verifier, evaluation, and future gate code read the persisted
snapshot value.

The current snapshot decoder rejects any schema version other than its current
constant. Therefore this feature requires an explicit versioned decoder:

- Snapshot version 1 remains readable and maps the absent field to
  `origin="unavailable"`.
- Snapshot version 2 requires a valid `file_selection` object and validates
  every path, source ID list, origin, cap, and repository identity.
- Unknown versions fail closed. A decoder must never silently accept a version
  2 object while ignoring a malformed provenance field.

The purity rule is:

> A file-selection assertion is evidence-grade only when it resolves to the
> persisted selection object and its raw, tenant-scoped commit IDs. Compressed
> context, ranked text, and later file-signal availability may describe it but
> may never replace it.

Legacy snapshots fail informationally, not deceptively: their selection origin
is `unavailable`; consumers must not infer `explicit` or `inferred` from their
other fields.

## 7. Compatibility And Failure Behavior

- Existing `files=None` and `files=[]` behavior continues to request
  inference.
- Existing callers that read no new field continue unchanged.
- MCP consumers receive an additive top-level `file_selection` object.
- Snapshot schema is explicitly bumped to version 2; the versioned decoder
  supports both version 1 and version 2. This is mandatory because the current
  decoder rejects version drift.
- A raw Git query error fails the brief build as its current retrieval failure
  path does. It must not produce `origin="none"` while swallowing a datastore
  failure.
- A source ID with no same-tenant raw Git record is an ordinary absence, not a
  retryable datastore error.
- A selected historical path is not evidence that it exists at the agent's
  current revision. When `repo_root` is available, structural retrieval records
  presence or absence separately; when it is unavailable, the selection is
  explicitly historical and unverified. The brief must not present a historical
  candidate as current filesystem truth.

## 8. Test-First Acceptance Plan

### Unit Tests

- Explicit inputs preserve stable deduplicated order and have no source IDs.
- Inferred output preserves source-memory order, per-commit path order,
  deduplication, and cap behavior.
- A shared path accumulates all qualifying source IDs in first-seen order.
- Empty/missing sources, invalid paths, and a cap below one are handled
  deterministically.
- No source ID appears in output unless it resolved raw Git data for that path.
- Snapshot encode/decode round-trips the exact object; a legacy snapshot yields
  `origin="unavailable"`.
- MCP wire serialization is explicit and complete.

### Database Tests

- Two tenants with the same source-like data cannot obtain each other's
  `files_changed` values through inference.
- A same-tenant raw commit source produces the expected provenance and selected
  file signals.
- A matching commit SHA in another repository or tenant cannot contribute a
  selected path.
- The persisted snapshot retains candidate paths even when one selected path
  lacks a file-signal row.

### Property Tests

Hypothesis-generated memory-source and raw-path maps prove:

- Output paths are unique, admissible, and never exceed the cap.
- Each output source ID belongs to that path's raw source mapping.
- Repeating a memory or a path cannot alter the first occurrence's order or add
  duplicates.
- Filtering a raw mapping to a tenant can only remove candidates; it cannot
  introduce a new path.

### Targeted Mutation Checks

The evaluator-owned suite must kill mutations that:

- remove the tenant predicate;
- remove or invert the cap check;
- emit a path with no supporting source ID;
- classify inferred paths as `explicit`;
- replace the persisted selection with `retrieved.files` during snapshotting.
- downgrade a version-2 snapshot to the legacy `unavailable` representation.

## 9. A/B Evaluation Task

### Normal Prompt For Both Arms

> Make implicit file selection auditable for high-level CHIPS tasks. When a
> brief is built without caller-selected files, expose the selected
> repository-relative paths and the historical commit IDs that justified each
> path. Preserve explicit caller-file semantics, stable ordering,
> deduplication, the candidate cap, snapshot replay, and tenant isolation.
> Add focused tests.

### Treatment-Only CHIPS Brief Requirements

Compile the brief from the unmodified pre-task revision and task text only. It
may include the actual retrieval, builder, model, snapshot, MCP, storage, and
test evidence selected by CHIPS. It must not include this design document,
hidden acceptance tests, implementation patches, or a manually supplied file
list. The evaluation worktrees are created from a base revision that predates
this task document and all evaluator-owned tests; otherwise the control agent
can discover the implementation plan by searching the repository.

### Independent Verification

Both worktrees run the same visible tests, evaluator-owned hidden tests,
Hypothesis properties, target mutations, Pyrefly, and the relevant full suite.
The review also checks changed paths against the six-module implementation
shape above. Correctness is mandatory; time, tokens, tool calls, failures, and
repair loops are comparative telemetry only after correctness succeeds.

## 10. Decisions And Tradeoffs

| Decision | Why | Rejected alternative |
| --- | --- | --- |
| Persist in `brief_snapshot`, not a new column | The value is immutable audit context and has no query requirement. | A duplicate JSONB column creates two authorities. |
| Preserve retrieval order | It explains selection relevance and preserves current behavior. | Sorting paths/sources would make provenance less causal. |
| Keep files out of EvidenceBundle | Generic file paths are not an approved citable evidence kind. | Extending EvidenceKind would widen Phase-1 hypothesis contracts unnecessarily. |
| Tenant-aware raw Git lookup now | Provenance must not expose cross-tenant raw history. | Documenting the existing implicit lookup would institutionalize a leak. |
| Treat legacy provenance as unavailable | Honesty is safer than reconstructing history from partial fields. | Guessing origin from `retrieved.files` creates false audit data. |

## 11. Implementation Gate

Implementation starts only after the section-12 truth-store gate and this
design are accepted as the task contract. The two-agent evaluation starts only
after the acceptance, property, and mutation suites are written and frozen
against the same base revision. Neither arm receives hidden tests or this
design document.

## 12. Adversarial Review And Mandatory Gates

### 12.1 Blocking Findings

| Finding | Why it fails the original design | Required correction |
| --- | --- | --- |
| Legacy snapshots cannot decode as proposed | `context_brief_from_snapshot` accepts exactly one schema version and requires every field. An absent field cannot become `unavailable` without versioned decoding. | Implement and test a v1/v2 decoder before adding the field. |
| A tenant predicate alone is not isolation | `cortex_git_commits` has a global SHA key, nullable tenant values, and existing harvester reads/writes that do not establish a repository identity. Identical SHAs can occur across forks or repositories. | Define a stable repository identity, migrate/backfill raw Git truth, and scope reads by both identity and tenant before exposing inferred provenance. |
| The task silently changed explicit-file behavior | The current code treats `files=[]` as an inference request and does not canonicalize caller paths. A new audit object could differ from paths actually sent downstream. | Canonicalize exactly once in the selection module and pass that tuple downstream. Preserve `None`/empty inference behavior; reject invalid non-empty caller paths. |
| Historical candidates can be stale | A path present in a source commit may be renamed, deleted, or generated at the current revision. | Keep selection and current-revision resolution separate; mark current existence only when independently checked. |
| The evaluation can leak the solution | A committed design or evaluator tests in either worktree gives the control arm implementation guidance. | Freeze a base revision before this task document and evaluator tests; hold those artifacts outside both agent worktrees. |
| Snapshot-only persistence has a discovery tradeoff | Snapshot is the right immutable authority, but it cannot efficiently answer cross-brief provenance analytics. | Keep snapshot authoritative now; add no duplicate column. Introduce a derived analytics projection later only after a demonstrated query need. |

### 12.2 Non-Blocking Risks

| Risk | Failure mode | Mitigation |
| --- | --- | --- |
| Semantic-memory order changes | Recompilation selects a different path order. | Treat the persisted snapshot as the historical decision; do not promise corpus-independent recomputation. |
| Candidate-source inflation | Repeated memories add redundant source IDs or grow payloads. | Stable dedup sources and paths; cap selected paths; retain only source IDs supporting selected paths. |
| Corrupt historical paths | An unsafe raw path reaches structural retrieval or falsely becomes `none`. | One shared admission function, rejected-count source status, and property tests. |
| Broad protocol change | Updating `HarvesterReadStore` breaks fakes and hidden callers. | Use a keyword-only scope object or compatibility adapter; run Pyrefly and protocol-contract tests before changing builder behavior. |
| Mutable local repository identity | A remote URL or root path changes and invalidates audit identity. | Registry-provisioned immutable repository ID, persisted with raw Git truth; no path-derived fallback. |
| Test cost | Database/property/mutation tests can make the paired experiment impractical. | Keep mutation targets to selection, snapshot, and scoped raw-Git query functions; use bounded Hypothesis examples and fixed seeds. |

### 12.3 Truth-Store Gate

Before compiler feature code, write and approve a narrow raw-Git identity
migration contract that answers all of the following:

1. What immutable `repository_id` identifies the harvested repository?
2. Is raw commit identity `(repository_id, sha)` or a separate immutable row
   ID, and which existing constraints/FKs require migration?
3. How are existing nullable-tenant commits backfilled or explicitly marked
   legacy/unscoped without allowing them into a production scoped selection?
4. Which harvester write, truth-read, rebuild, and test-fixture paths must pass
   the same scope object?
5. Which composite indexes prove the one-query candidate lookup remains bounded
   as the corpus grows?

This gate is not an auth project. It is the minimum data-identity contract
required for a brief to truthfully state where an inferred path came from.

### 12.4 Simplified, Full-Scope Delivery Sequence

The feature remains complete, but implementation is decomposed to avoid a
cross-layer rewrite:

1. **Truth identity slice:** establish repository-scoped raw Git identity,
   migration/backfill behavior, scoped protocol methods, and database proofs.
2. **Selection domain slice:** add one pure `file_selection` module with
   canonicalization, path admission, cap, ordering, and provenance tests.
3. **Compiler integration slice:** create selection once in `_retrieve`, pass
   it to downstream retrieval, and attach it to `ContextBrief`.
4. **Snapshot/wire slice:** introduce v2 snapshot support, v1 read fallback,
   explicit MCP serialization, and lossless replay tests.
5. **Evaluation slice:** create a clean pre-task base, hidden evaluator suite,
   and two isolated agent runs only after the previous slices are green.

This sequence does not cut behavior. It localizes storage identity, pure
selection logic, compiler orchestration, and public serialization so that each
has a focused test seam and a reversible failure boundary.
