"""Frozen-source callbacks for the live forward-pilot orchestration seam."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from chips.evaluation.forward import ForwardTask, PersistedBrief
from chips.evaluation.forward_baseline import ForwardBaseline
from chips.evaluation.forward_baseline_compiler import (
    ConnectionFactory,
    compile_forward_brief_in_baseline,
)
from chips.evaluation.forward_baseline_harvester import (
    FreshnessChecker,
    MigrationRunner,
    provision_forward_evidence_in_baseline,
)
from chips.evaluation.runtime import (
    ForwardTaskEvidence,
    ReplayRuntimeConfig,
    _assert_database_is_fresh,
    _migrate,
)


FrozenEvidenceProvisioner = Callable[..., ForwardTaskEvidence]
FrozenBriefCompiler = Callable[..., PersistedBrief]


@dataclass(frozen=True, slots=True)
class FrozenSourceCallbacks:
    """Provenance-safe callbacks accepted by ``run_clean_forward_pilot``."""

    provision_evidence: Callable[..., ForwardTaskEvidence]
    prepare_persisted_brief: Callable[[ForwardTask, ForwardTaskEvidence], PersistedBrief]
    assert_fresh: FreshnessChecker
    migrate: MigrationRunner
    connection_factory: ConnectionFactory


def make_frozen_source_callbacks(
    *,
    tenant_id: str | None,
    repository_id: str,
    environment: Mapping[str, str],
    daemon_kwargs: Mapping[str, Any],
    connection_factory: ConnectionFactory,
    baseline_python_executable: str | None = None,
    assert_fresh: FreshnessChecker = _assert_database_is_fresh,
    migrate: MigrationRunner = _migrate,
    provisioner: FrozenEvidenceProvisioner = provision_forward_evidence_in_baseline,
    compiler: FrozenBriefCompiler = compile_forward_brief_in_baseline,
) -> FrozenSourceCallbacks:
    """Bind evidence and treatment compilation to one frozen worktree and target."""
    frozen_environment = dict(environment)
    frozen_daemon_kwargs = deepcopy(dict(daemon_kwargs))

    def provision_evidence(
        task: ForwardTask,
        *,
        baseline: ForwardBaseline,
        config: ReplayRuntimeConfig,
    ) -> ForwardTaskEvidence:
        return provisioner(
            task,
            worktree=baseline.worktree,
            config=config,
            environment=dict(frozen_environment),
            daemon_kwargs=deepcopy(frozen_daemon_kwargs),
            assert_fresh=assert_fresh,
            migrate=migrate,
            # E1: harvest under the same scope the treatment brief is compiled in.
            repository_id=repository_id,
            tenant_id=tenant_id,
        )

    def prepare_persisted_brief(
        task: ForwardTask,
        evidence: ForwardTaskEvidence,
    ) -> PersistedBrief:
        compiler_kwargs: dict[str, Any] = {
            "worktree": evidence.worktree,
            "tenant_id": tenant_id,
            "repository_id": repository_id,
            "database_url": evidence.target.url,
            "environment": dict(frozen_environment),
            "connection_factory": connection_factory,
        }
        if baseline_python_executable is not None:
            compiler_kwargs["python_executable"] = baseline_python_executable
        return compiler(
            task,
            **compiler_kwargs,
        )

    return FrozenSourceCallbacks(
        provision_evidence=provision_evidence,
        prepare_persisted_brief=prepare_persisted_brief,
        assert_fresh=assert_fresh,
        migrate=migrate,
        connection_factory=connection_factory,
    )
