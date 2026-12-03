# Source-proof contract for agent briefs

`get_context_brief` serves agent content only when every claim in the canonical
projection has an exact, resolvable source proof. The run-specific brief ID,
generation time, and latency remain outside that content. `agent_brief_sha256`
identifies the canonical payload, not the truth of its claims.
The MCP build does not invoke the LLM compressor because its summary is neither
part of the proved payload nor needed for the persisted source evidence.

Set `CHIPS_REPO_ROOT` to the root of the repository being briefed. Explicitly
selected paths are bound to `HEAD` only when all are tracked and clean. A dirty
or untracked path cannot silently inherit a commit ID. Selected paths in any
brief must also exist in the current clean revision.

The supported v1 proof for a citable evidence or constraint item is an exact
Git span in `refs.evidence_refs`:

```json
{
  "revision": "<full Git commit ID>",
  "path": "src/example.py",
  "start_line": 12,
  "end_line": 14,
  "quote": "<exact source lines joined by newline>"
}
```

The evidence item's `text` must equal `quote`. Chips reads the blob at that
revision and checks the specified UTF-8 lines exactly after newline splitting.
A linked file, a database row ID, a content hash, or an LLM paraphrase alone
does not prove a claim. This contract proves that the *quoted source text*
existed at that location; it does not prove an inference about that text.

Projection schema v2 keeps that full quote in the persisted audit bundle but
does not send it twice to the coding agent. A compact wire evidence item has
one exact `text` excerpt and a typed `git_span` reference with `revision`,
`path`, `start_line`, `end_line`, and `quote_sha256` in place of `quote`.
For a large structural function, a deterministic task-matched branch/call
window may be sent instead of the whole function. Before MCP serves the
projection, it verifies the compact excerpt and hash against the exact Git
lines again. If no confident short window is found, the full proved text is
retained. The default projection selects at most two evidence items: a
task-named structural symbol and a source-backed memory when present.

All projected constraints and policy claims need corresponding proved spans.
Learned constraints can use `source_kind="git_span"` and a JSON `source_ref`
containing `revision`, `path`, `start_line`, and `end_line`; their text is
checked as the exact quote. The agent payload includes the constraint evidence
IDs and references, not just constraint text. The compiler's imperative
`MUST NOT`/`INVARIANT` rendering is tied to that proved constraint through a
deterministic `rendered_text` reference. Other `source_kind` values do
not grant source proof.
Symbols and related-test associations are withheld until they have their own
source-span proof. Existing free-form or empty `evidence_refs` records will
therefore generally fail this gate; they need source-backed re-ingestion, not
a fabricated reference.

On failure, the MCP tool returns `status: "unverified"`, the persisted brief ID,
and proof issues only. It does not return the summary, raw memories, evidence
bundle, or agent payload. On success it returns `status: "verified"`, the
canonical agent payload and its SHA-256, plus minimal per-run metadata. The
lossless brief remains in the audit store for investigation.

This is intentionally a narrow v1 gate. It can prove exact source quotations
and clean file selection. It cannot prove that a natural-language inference is
entailed by a quotation, that a test association is correct, or that a metric
derived from history is accurate. Such claims remain unavailable until Chips
has deterministic, testable proof adapters for those derivations.
