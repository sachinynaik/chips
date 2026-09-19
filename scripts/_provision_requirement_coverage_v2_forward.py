"""Provision and inspect the current-source requirement-coverage pilot brief."""

from pathlib import Path

import psycopg

from chips.compiler.brief_composition_diagnostics import diagnose_brief_composition
from chips.evaluation.environment import ensure_replay_database, replay_database_target
from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_baseline import isolated_forward_baseline
from chips.evaluation.forward_baseline_compiler import compile_forward_brief_in_baseline
from chips.evaluation.runtime import ReplayRuntimeConfig, provision_forward_task_evidence


DATABASE_URL = (
    "postgresql://postgres:postgres@127.0.0.1:5498/"
    "chips_replay_forward_requirement_coverage_v2_r5"
)
REPOSITORY_ID = "81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa"
TASK = ForwardTask(
    task_id="forward-requirement-coverage-v2",
    task_text=(
        "Extend CHIPS briefs with explicit requirement-to-evidence coverage. Add an "
        "optional requirements: list[str] | None input to brief compilation and a "
        "requirement_coverage projection on ContextBrief. Each requirement must receive "
        "a stable requirement ID and a deterministic coverage result: covered with one "
        "or more lossless EvidenceBundle citation IDs, or uncovered with a concrete "
        "reason. Coverage must be derived only from the brief's lossless EvidenceBundle, "
        "never from compressed context or inferred prose. Persist it in ContextBrief "
        "snapshots and expose it through the MCP brief response without changing existing "
        "behavior when requirements are omitted. Each response item must have "
        "requirement_id, requirement, status, evidence_ids, and reason; covered has "
        "nonempty evidence_ids and no reason, while uncovered has no IDs and a nonblank reason."
    ),
    base_revision="ed75786de1928315cd767d1ad45e06a5084359fa",
    acceptance_contract_artifact_id="contract:forward-requirement-coverage-v2",
    task_kind="feature",
    source_refs=("contract:forward-requirement-coverage-v2",),
    requires_property_evidence=True,
    requires_mutation_evidence=True,
    brief_relevance_anchors=("ContextBrief", "snapshot", "MCP"),
)
ENVIRONMENT = {
    "CHIPS_EMBEDDING_PROVIDER": "e5",
    "CHIPS_E5_BASE_URL": "http://127.0.0.1:38002",
    "CHIPS_E5_MODEL": "intfloat/multilingual-e5-base",
    "CHIPS_E5_VERSION": "local-azimuth-e5-base-unverified-revision",
    "CHIPS_E5_DIMENSIONS": "768",
    "CHIPS_E5_API_STYLE": "openai",
}
CONFIG = ReplayRuntimeConfig(
    database_url=DATABASE_URL,
    embedding_environment=ENVIRONMENT,
    repository_id=REPOSITORY_ID,
    tenant_id=None,
)


def main() -> None:
    target = replay_database_target(DATABASE_URL, task_id=TASK.task_id)
    ensure_replay_database(target)
    with isolated_forward_baseline(
        TASK,
        repository=Path(r"C:\\e\\chips-current-source-r3"),
        worktree_root=Path(r"C:\\e\\chips-forward-current"),
    ) as baseline:
        evidence = provision_forward_task_evidence(TASK, baseline=baseline, config=CONFIG)
        brief = compile_forward_brief_in_baseline(
            TASK,
            worktree=baseline.worktree,
            tenant_id=None,
            repository_id=REPOSITORY_ID,
            database_url=evidence.target.url,
            environment=ENVIRONMENT,
            connection_factory=lambda: psycopg.connect(evidence.target.url),
        )
    diagnostic = diagnose_brief_composition(brief.brief).to_payload()
    selection = {
        "origin": brief.brief.file_selection.origin.value,
        "repository_id": str(brief.brief.file_selection.repository_id),
        "items": [item.path for item in brief.brief.file_selection.items],
        "rejected_candidate_count": brief.brief.file_selection.rejected_candidate_count,
    }
    print(
        {
            "base_revision": brief.compiler_revision,
            "harvested_count": evidence.harvested_count,
            "brief_id": str(brief.brief.brief_id),
            "file_selection": selection,
            "composition_diagnostic": diagnostic,
            "projection_length": len(brief.brief.compressed_context),
        }
    )


if __name__ == "__main__":
    main()
