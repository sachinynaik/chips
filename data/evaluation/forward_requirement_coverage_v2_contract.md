# Forward Pilot Acceptance Contract: Requirement Coverage v2

**Evaluator-owned artifact.** This contract is created at the pre-task revision
and must not be copied into either agent worktree or included in either agent
prompt.

## Task Identity

- Task ID: `forward-requirement-coverage-v2`
- Base revision: `ed75786de1928315cd767d1ad45e06a5084359fa`
- Task kind: `feature`
- Contract version: `2`
- Required evidence: property test and targeted mutation test

## User Prompt

> Extend CHIPS briefs with explicit requirement-to-evidence coverage. Add an
> optional `requirements: list[str] | None` input to brief compilation and a
> `requirement_coverage` projection on `ContextBrief`. Each requirement must
> receive a stable requirement ID and a deterministic coverage result:
> `covered` with one or more lossless EvidenceBundle citation IDs, or
> `uncovered` with a concrete reason. Coverage must be derived only from the
> brief's lossless EvidenceBundle, never from compressed context or inferred
> prose. Persist it in ContextBrief snapshots and expose it through the MCP
> brief response without changing existing behavior when requirements are
> omitted. Each response item must have `requirement_id`, `requirement`,
> `status`, `evidence_ids`, and `reason`; `covered` has nonempty
> `evidence_ids` and no reason, while `uncovered` has no IDs and a nonblank
> reason.

## Mandatory Acceptance Checks

1. The compiler accepts optional ordered requirements without changing existing
   callers that omit them.
2. Each nonblank requirement has a stable ID derived from normalized content,
   not list position. Duplicate normalized requirements are rejected.
3. A `covered` result cites one or more canonical EvidenceBundle IDs that
   resolve against the same brief bundle at point of use.
4. An `uncovered` result has no citations and gives a deterministic reason. It
   must not be silently promoted by an embedding score, compressed text, or an
   unavailable source.
5. A dangling, malformed, cross-brief, or compressed-projection citation fails
   closed during construction and snapshot decode.
6. Snapshot serialization followed by decoding preserves requirements and their
   coverage results exactly. Older snapshots without requirements remain
   decodable under the established compatibility contract.
7. The MCP brief response exposes the complete coverage projection, including
   uncovered requirements, with stable ordering and no UUID objects.
8. Requirements omitted by the caller produce an empty coverage list, not an
   `uncovered` synthetic requirement.
9. Targeted compiler, snapshot, MCP, property, mutation, and full repository
   regression tests pass.

## Adversarial Cases

- Reordering distinct requirements changes display order only, never their IDs
  or evidence citations.
- Whitespace or case-only variants collide as duplicates.
- A cited ID that exists in another brief's bundle is rejected.
- A compressed pointer or rendered text is not a valid citation identity.
- No eligible evidence produces `uncovered`, even when ranked soft context is
  nonempty.
- A bundle with only hard constraints cannot claim a feature requirement is
  covered unless a canonical constraint citation is explicitly eligible.
- Existing brief/MCP callers that do not send requirements remain compatible.

## Evaluator-Owned Property And Mutation Checks

### Property

For arbitrary unique requirement lists and a fixed lossless EvidenceBundle,
coverage construction and snapshot round-trip are deterministic. Every
`covered` citation resolves to the owning bundle; every `uncovered` result has
no citations.

### Targeted Mutations

The evaluator must kill at least these mutations:

- replace an `uncovered` result with `covered` when no eligible citation exists;
- derive a requirement ID from list position;
- accept a citation from a different bundle;
- serialize coverage but omit it during snapshot decode;
- omit uncovered requirements from the MCP response.

## Changed-Path Policy

Expected production paths are limited to the brief model, a focused requirement
coverage module, builder assembly, lossless snapshot codec, and MCP brief
serialization. Tests and compatibility fixtures are expected. Changes outside
those areas require explicit task justification during review.

## Isolation

The evaluator owns this contract and all hidden property/mutation checks. The
control arm receives only the User Prompt. The treatment arm receives the same
prompt plus a persisted CHIPS brief compiled from the unchanged base revision.
