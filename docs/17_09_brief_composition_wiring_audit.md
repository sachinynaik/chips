# Brief Composition And Value-Wiring Audit

**Date:** 2026-09-17
**Status:** blocking design-and-wiring audit. No retrieval, ranking, compression, or agent-facing
behavior may change from this audit without a new test-first slice.
**Scope:** the built context-compiler and forward usefulness evaluation. This is not a claim that
the target Foundry, Materials, or four-store control plane is implemented.

## 1. Decision

CHIPS must first prove that its **built** context-compiler converts a high-level engineering task
into a smaller, actionable, deterministic, evidence-grounded brief for a coding agent. The recent
forward evaluation is **inconclusive**, not a CHIPS win or loss: all candidate implementations
failed the evaluator-owned duplicate-normalization contract.

Do not add a structural-retrieval fallback, change rank weights, add models, or expand the target
architecture from this result. The immediate issue is that the system has no single, tested
agent-facing brief projection. The evaluation supplied an internal lossless persistence snapshot
to the agent instead.

## 2. Authority And Reading Order

This audit was read under `docs/design_docs/18_06/A0-architecture-reconciliation.md`.

| Authority | What it governs | Audit conclusion |
| --- | --- | --- |
| `A0-architecture-reconciliation.md` | built vs target interpretation | `BriefBuilder`/Postgres/pgvector is built. Foundry, DRC, Oxigraph, Refinery, and production gating are targets, not partial current brief features. |
| `CHIPS CORTEX V1 Spec.md` | original executable compiler shape | Task -> evidence retrieval -> ranked bounded brief -> MCP is the built product lineage; old model/schema details are historical where later documents supersede them. |
| `09_09_chips_product_contract_and_usefulness_gate.md` | product promise | The product is a context compiler and learning sidecar, not a coding agent or generic summary tool. |
| `11_09_chips_agent_value_evaluation_protocol.md` | forward evaluation | Correctness is primary; a weak high-level brief is a product gap, never an excuse to insert manually chosen paths. |
| `13_09_implicit_file_selection_provenance_design.md` | high-level task path selection | Semantic memory source commits -> scoped raw Git paths -> selected files -> structural/test retrieval is the intended built path. It must remain auditable and lossless. |
| `02_06_execution_ledger.md` | build readiness for 02_06 foundation capabilities | Learning consumers remain verifier-gated. It does not authorize substituting target control-plane work for the brief usefulness proof. |
| `chips-build-brief.md`, `chips-materials-layer-spec.md`, `chips-yield-and-spof-addendum.md` | target direction and purity constraints | Their purity law applies now: agent-facing compression is a projection; lossless evidence remains the source for audit, evaluation, and future gating. Their Foundry/Materials mechanisms are not dependencies of the current brief MVP. |
| `chips-reversible-compression-note.md` | target compression safety contract | Current compression has a lossless snapshot, but not the specified pointer/dereference projection contract. Do not claim that target capability is built. |

The remaining target-lineage documents are governed by A0's status register and are intentionally
not used as evidence that an unbuilt component is available to improve today’s brief.

## 3. The Product Value Chain That Must Work

For a normal feature request, issue, or bug report, the agent should receive this chain:

```text
high-level task
  -> deterministic task embedding and scoped memory retrieval
  -> source-linked raw Git candidate-file selection
  -> file signals, structural symbols, related tests, diffs, constraints
  -> deterministic ranking/reranking and bounded selection
  -> explicit agent-facing brief projection
  -> coding-agent investigation/change
  -> independent verifier and lossless outcome/write-back
```

The brief must answer, without pretending certainty:

1. What must not change? (`hard_constraints`, with provenance where available.)
2. What evidence is relevant and citable? (stable lossless IDs, concise labels, and text.)
3. Which files/symbols/tests are likely relevant, and why? (selection provenance and source status.)
4. What data is missing or unavailable? (never silently converted to an empty success.)
5. What should the agent verify? (retrieved tests/checks only when grounded; otherwise an explicit gap.)

The lossless persistence artifact supports replay, verifier, audit, feedback, and future gates. It
is not automatically the right payload for an agent with a context budget.

## 4. Confirmed Built Wiring

The core pipeline is materially more complete than older target documents imply:

| Stage | Confirmed current code | Value / limitation |
| --- | --- | --- |
| Task retrieval | `BriefBuilder._embed` and `_retrieve` call the configured embedding provider and tenant-aware memory retrieval. | Real retrieval, but usefulness depends on corpus relevance and embedding-space compatibility. |
| High-level file inference | `candidate_file_selection_from_memories` resolves retrieved memory `source` values against `RepositoryScope`-scoped raw Git history. | Correct intended seam. Without a repository scope it intentionally emits `unavailable`, not invented provenance. |
| Code/test signals | Selected paths feed file signals, AST structural retrieval, co-change-derived related tests, and scoped diffs. | This is downstream of selection; it cannot help when semantic source memories do not resolve to candidate paths. |
| Constraints | Static policy, learned constraints, memory invariants, and findings assemble into an uncompressed hard layer. | Built and useful, but its lossless citable representation is incomplete; see Section 5. |
| Evidence identity | `EvidenceBundle` is assembled after reranking, persisted in the snapshot and `cortex_briefs`, and emitted by MCP. | Stable IDs exist for citable memory/diff/finding/structural evidence. |
| Audit persistence | `brief_snapshot` stores retrieved signals, source statuses, selection provenance, compression trace, and bundle. | The correct lossless audit boundary. |
| Evaluation integrity | Forward orchestration binds a baseline revision, evidence database, persisted brief, counterbalanced arms, and evaluator-owned verification. | Strong evaluation infrastructure. The treatment payload is presently wrong for measuring the product claim. |

## 5. Confirmed Value-Wiring Defects

### P0: The forward evaluator sends an audit snapshot, not an agent brief

`chips.evaluation.codex_exec_runner.build_codex_prompt` serializes the entire
`context_brief_to_snapshot(...)` JSON into `<chips-brief>`. That snapshot includes overlapping
copies of retrieved items, ranked signals, the full `EvidenceBundle`, hard constraints, and
`compressed_context`.

This violates the product contract’s "smallest evidence-grounded brief" requirement. It also makes
the experiment unable to isolate the value of the compressed/projection layer: the agent receives
both the compressed summary and much of its source material, often more than once. The observed
treatment input-token increase is therefore a predictable confound, not evidence that CHIPS
retrieval itself is harmful.

**Required correction:** define a separate, versioned `AgentBriefProjection`. The snapshot remains
lossless and evaluator-only. The projection is the sole payload supplied to an agent in normal MCP
and forward-pilot paths.

### P0: Two MCP brief responses have drifted

`chips.mcp.server.get_context_brief` and `BriefModule.get_context_brief` only share the serializers
for `EvidenceBundle` and `FileSelection`. The module response includes ranked signals and retrieved
memories; the server response omits them. Neither response exposes a complete explicit agent-facing
composition of selected tests, structural symbols, diffs, source availability, and evidence
citations.

The same task can therefore yield materially different usable context depending on which MCP entry
point a consumer calls. This is a public-contract defect, not presentation polish.

**Required correction:** one shared projection serializer, with compatibility-tested versioning.
Do not solve this by blindly making both routes emit the full snapshot.

### P1: Compression is not a citable, reversible agent projection

`OllamaCompressor._build_prompt` supplies category and text but not stable evidence IDs. A model
summary can therefore omit provenance or introduce wording that is not a source artifact. The
existing compression trace records kept/dropped item IDs for audit, but agent consumers cannot
dereference a dropped item from the brief. This is below the target reversible-compression contract,
which remains correctly marked aspirational.

**Required correction:** until pointer tokens exist, the agent projection must carry a bounded,
citable evidence list alongside any summary. The evaluator and verifier continue to read the
lossless snapshot only. No LLM-generated summary may be treated as evidence identity.

### P1: EvidenceBundle does not represent the whole hard layer

`BriefBuilder` constructs the bundle from `learned` constraints and soft items. The rendered hard
layer additionally contains static policy restrictions and invariant/contract memories. Those
non-negotiables have no uniform stable citable identity in the bundle even though they influence
the agent’s edit boundary.

**Required correction:** decide and document identity/provenance for each hard-layer source before
claiming a complete contradiction or outcome-citation contract. Do not manufacture IDs from rendered
strings without defining their source identity and lifecycle.

### P1: The current relevance gate proves only textual presence

The uncommitted `assert_brief_relevance` change checks task-declared anchors against lossless
bundle label/text. That is a useful pre-dispatch rejection, and it correctly rejected the latest
brief for missing `snapshot` and `MCP` evidence. It does **not** prove that the agent-facing
projection contains the relevant evidence, that candidate files were selected, or that relevant
tests/constraints are available.

**Required correction:** retain the gate only as evaluator preflight, then extend its contract
after the agent projection is defined. It must remain a testable coverage assertion, not a new
ranking heuristic or an opportunity to hand-curate paths.

## 6. Unproven Cause Of The Failed High-Level Retrieval

The failed pilot brief did not contain lossless evidence for the task’s `snapshot` and `MCP`
anchors and did not provide the intended focused code/test guidance. The following causes remain
distinct and unproven:

1. no retrieved semantic memories had usable Git `source` identifiers;
2. retrieved sources did not resolve in the configured repository scope;
3. source commits resolved but their paths were unsafe, stale, or outside the baseline;
4. selection succeeded but file signals/structural extraction/test association had no matching
   current data;
5. the governor short-circuited secondary sources;
6. the task embedding/corpus lacked discriminative pre-task evidence.

No retrieval code should change until a per-brief diagnostic records the count and IDs at each
boundary above. The intended path in `13_09_implicit_file_selection_provenance_design.md` is already
implemented; the next question is why its prerequisites were absent for this corpus and task.

## 7. Required AgentBriefProjection Contract

Before implementation, write tests that pin this exact separation:

| Concern | Lossless `ContextBrief` snapshot | `AgentBriefProjection` |
| --- | --- | --- |
| Purpose | persistence, replay, verifier, audit, outcome linkage | one bounded coding-agent input |
| Content | complete retrieved state, bundle, statuses, provenance, traces | task, hard constraints, bounded cited evidence, selected paths/symbols/tests, availability/gaps, concise summary/pointers |
| Compression | may record projection trace; never becomes truth | permitted only for context economy; no source identity is lost |
| Identity | full original IDs and payloads | cites original IDs or dereferenceable pointers only |
| Consumer | CHIPS services/evaluator/verifier | MCP coding-agent clients and forward-pilot treatment only |
| Failure | malformed snapshot fails closed | unavailable/missing source is explicit; a truth-required dereference fails closed |

Minimum projection acceptance tests:

1. Agent payload is materially smaller than the snapshot and contains no duplicated full evidence
   text across summary, retrieved data, and bundle.
2. Every displayed citable item has a stable ID resolvable against the persisted bundle.
3. Hard constraints are verbatim and preserve source/provenance where identity exists.
4. File selection, structural context, related tests, and source statuses are represented distinctly;
   absence remains `not_provided`, `unavailable`, or `not_configured`, never silently omitted.
5. Both MCP routes and the forward evaluator serialize byte-equivalent projections for the same
   brief/version.
6. The evaluator rejects a treatment projection missing predeclared evidence coverage, without
   examining compressed-only text.
7. The projection contains no evaluator-only acceptance contract, post-task truth, or hidden paths.

## 8. Corrective Sequence

1. **Freeze the current requirement-coverage run as inconclusive.** Retain raw arm data and the
   result report. Do not compare costs as an accepted CHIPS/control result.
2. **Complete this audit with a per-brief diagnostic.** Read the persisted lossless snapshot and
   record source-memory IDs, scoped raw-Git resolutions, selected/rejected paths, structural/test
   statuses, governor decision, bundle categories, and projection size. This is observation only.
3. **Write the agent-projection contract and tests first.** Include an explicit backwards-compatible
   MCP version decision. No retrieval algorithm change belongs in this slice.
4. **Implement one projection renderer and shared MCP/evaluator serializer.** Keep it deterministic
   and bounded; preserve the snapshot as the separate audit artifact.
5. **Re-run relevance diagnosis on the same high-level task.** If the selection inputs are empty,
   treat it as a corpus/harvester readiness gap. If inputs exist but the projection is weak, fix the
   projection only. If evidence exists but ranking excludes it, then and only then design a narrow
   retrieval/ranking change.
6. **Choose a fresh task and rerun the counterbalanced pilot.** It must have a predeclared
   acceptance/property/mutation plan and a clean frozen baseline. Cost comparison is reported only
   if at least one arm reaches independently accepted correctness.

## 9. Explicit Non-Work

This correction does not authorize:

- target Foundry/DRC/gate implementation;
- Dolt, Oxigraph, Qdrant, Cognee, Letta, graph/refinery, federation, or production gating;
- semantic LLM judging or automatic constraint activation;
- a new embedding model, reranker, or compressor dependency;
- manually adding likely implementation files to a treatment brief;
- using the full audit snapshot as an agent payload merely to avoid designing a projection.

## 10. Audit Outcome

The built compiler has the right raw ingredients, including source-linked file selection,
structural/test retrieval, constraints, stable evidence IDs, snapshots, and an independent
evaluation harness. It is not yet wired into the product shape that the usefulness protocol
claims to evaluate. The next value-bearing change is therefore an explicit, tested,
lossless-evidence-backed **agent brief projection**, preceded by diagnostics that distinguish a
missing corpus from a ranking or rendering failure.

## 11. Implementation Record (2026-09-17)

The first corrective slice is implemented and covered by focused tests:

- `compiler.agent_brief` now renders a deterministic, bounded agent projection from a valid
  lossless `ContextBrief`. It excludes `compressed_context`, snapshot-only retrieval copies, and
  ranked-signal internals; citable soft evidence retains canonical IDs.
- The forward Codex treatment prompt uses that projection rather than serializing the full snapshot.
- Both MCP brief routes expose the same additive `agent_brief` field through one shared adapter.
  Existing response fields remain for compatibility; `agent_brief` is `null` only for a legacy brief
  without a lossless bundle.
- `OllamaCompressor` is deterministic by default. Legacy LLM summarization requires explicit
  `CHIPS_ENABLE_LLM_COMPRESSION=1`; no agent-facing projection uses it.
- `BriefCompositionDiagnostic` records only snapshot-provable boundaries. Relevance-preflight
  failures now retain that diagnostic rather than asserting an unobserved raw-Git root cause.

The next evaluation gate is still unchanged: compile a fresh pre-task brief, inspect its persisted
diagnostic, and dispatch agents only if its declared lossless relevance coverage passes. This work
does not convert the previous ineligible comparison into usefulness evidence.

## 12. Compile-Only Pre-Dispatch Diagnostic (2026-09-18)

The requirement-coverage task was compiled against a clean `cd22b04` worktree and a disposable
evaluation database. The relevance preflight rejected the treatment before any agent dispatch:

- The persisted brief (`cbb0ba4a-b14a-4b17-bd3a-63307b980982`) retrieved five memory and five
  structural items, but none of the five source commit IDs resolved to a selected path.
- The diagnostic reported `file_selection_origin: unavailable`, zero selected files, zero related
  tests, and all secondary file/test signal sources as `not_configured`; the governor also
  short-circuited secondary retrieval.
- The declared lossless anchors `snapshot` and `MCP` were absent from the persisted evidence, so
  dispatch was correctly rejected. No control or treatment coding agent ran.

Read-only inspection established the immediate prerequisite failure: all 129 rows in
`cortex_git_commits` had `repository_id IS NULL` and `tenant_id IS NULL`. The scoped raw-Git
selection path therefore had no repository domain from which to admit files. This is an evaluator
corpus/provisioning failure, not evidence that the ranker, reranker, or projection should change.

The next pilot must provision and harvest a fresh disposable corpus with a stable repository scope
(and consistent tenant identity where enforcement is enabled), then compile and inspect the same
pre-dispatch diagnostic before agents run. The prior four-arm result remains ineligible; this
compile-only rejection is retained as the causal evidence for rebuilding the corpus rather than
altering retrieval heuristics.

## 13. Scoped Evaluator Repair (2026-09-18)

The forward-evaluation runtime now carries an explicit canonical `repository_id` and optional
`tenant_id` through both evidence provision and baseline compilation. Forward evidence provisioning
rejects an unscoped configuration before a disposable database is migrated or the harvester runs;
the frozen compiler subprocess receives the same values as `CHIPS_REPOSITORY_ID` and
`CHIPS_TENANT_ID`. This closes the configuration route that produced the unscoped corpus above.

The repair does not alter retrieval, ranking, embeddings, or the task prompt. Its only purpose is
to make the existing scoped raw-Git selection contract executable and auditable in a fresh pilot.

## 14. Scoped Pre-Dispatch Result (2026-09-18)

The fresh repository-only corpus harvested 130 commits and produced brief
`d3458b10-e38a-4cae-b15a-54c9250fde5a`. Its five memory sources all resolved to inferred,
source-linked paths (15 selected files), including `src/chips/mcp/server.py` and
`src/chips/mcp/modules/brief.py` from the EvidenceBundle implementation history.

The first relevance check still rejected the brief because it looked only at EvidenceBundle text.
That was an evaluator false negative: source-linked `FileSelection` paths are lossless provenance,
not compressed prose. The gate now considers only bundle labels/text plus selected paths that carry
raw commit IDs. It continues to reject compressed-only matches and paths without source provenance.
The persisted brief passes the revised pre-dispatch check; agent execution remains a separate,
not-yet-run experiment stage.
