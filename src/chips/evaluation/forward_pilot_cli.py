"""Shared explicit configuration builder for reproducible forward-pilot CLIs."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path
from collections.abc import Sequence

from chips.evaluation.codex_exec_runner import CodexExecConfig
from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_artifacts import ForwardPilotReproducibility
from chips.evaluation.forward_file_signals_runner import ForwardPilotConfig
from chips.evaluation.runtime import ReplayRuntimeConfig


def parse_forward_pilot_args(
    argv: Sequence[str] | None = None,
    *,
    description: str | None = None,
) -> argparse.Namespace:
    """Parse the explicit, task-neutral forward-pilot operator contract."""

    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--repository-id", required=True)
    parser.add_argument("--base-revision", required=True)
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--baseline-worktree-root", type=Path, required=True)
    parser.add_argument("--arm-worktree-root", type=Path, required=True)
    parser.add_argument("--evaluator-root", type=Path, required=True)
    parser.add_argument("--evaluation-id", required=True)
    parser.add_argument(
        "--arm-order",
        choices=("baseline-first", "chips-first"),
        default="baseline-first",
        help="Order for task-specific paired screens; both arms still run.",
    )
    parser.add_argument(
        "--reuse-brief-artifact-id",
        help="Reuse an already persisted task brief for a counterbalanced repeat.",
    )
    parser.add_argument("--dependency-lock-identity", required=True)
    parser.add_argument("--environment-identity", required=True)
    parser.add_argument("--embedding-base-url", required=True)
    parser.add_argument("--embedding-model", required=True)
    parser.add_argument("--embedding-version", required=True)
    parser.add_argument("--embedding-dimensions", type=int, required=True)
    parser.add_argument(
        "--embedding-api-style",
        choices=("chips", "openai"),
        required=True,
        help="Explicit wire contract for the configured embedding endpoint.",
    )
    parser.add_argument(
        "--harvester-embedding-base-url",
        default="http://localhost:11434",
        help="Ollama-compatible endpoint used only by frozen harvester evidence capture.",
    )
    parser.add_argument(
        "--harvester-embedding-model",
        default="nomic-embed-text",
        help="Embedding model identity used only by frozen harvester evidence capture.",
    )
    parser.add_argument("--artifact-tenant-id", default="evaluator")
    parser.add_argument("--brief-tenant-id")
    parser.add_argument("--codex-model")
    parser.add_argument("--codex-timeout-seconds", type=float, default=600.0)
    parser.add_argument(
        "--baseline-python-executable",
        help="Interpreter from the frozen baseline lockfile environment.",
    )
    return parser.parse_args(argv)


def build_forward_pilot_config(
    args: argparse.Namespace,
    *,
    make_task: Callable[[str], ForwardTask],
    harness_task: str,
) -> ForwardPilotConfig:
    """Build a fully explicit config without coupling it to an evaluator task."""

    codex_timeout_seconds = getattr(args, "codex_timeout_seconds", 600.0)

    return ForwardPilotConfig(
        task=make_task(args.base_revision),
        repository=args.repository,
        baseline_worktree_root=args.baseline_worktree_root,
        arm_worktree_root=args.arm_worktree_root,
        runtime_config=ReplayRuntimeConfig(
            database_url=args.database_url,
            repository_id=args.repository_id,
            ollama_base_url=args.harvester_embedding_base_url,
            ollama_model=args.harvester_embedding_model,
        ),
        artifact_tenant_id=args.artifact_tenant_id,
        brief_tenant_id=args.brief_tenant_id,
        environment={
            "CHIPS_EMBEDDING_PROVIDER": "e5",
            "CHIPS_E5_BASE_URL": args.embedding_base_url,
            "CHIPS_E5_MODEL": args.embedding_model,
            "CHIPS_E5_VERSION": args.embedding_version,
            "CHIPS_E5_DIMENSIONS": str(args.embedding_dimensions),
            "CHIPS_E5_API_STYLE": args.embedding_api_style,
        },
        daemon_kwargs={"poll_interval": 60},
        evaluator_root=args.evaluator_root,
        codex_config=CodexExecConfig(
            model=args.codex_model, timeout_seconds=codex_timeout_seconds
        ),
        evaluation_id=args.evaluation_id,
        baseline_python_executable=args.baseline_python_executable,
        reproducibility=ForwardPilotReproducibility(
            dependency_lock_identity=args.dependency_lock_identity,
            model_config={"codex_model": args.codex_model or "default"},
            harness_config={"forward_task": harness_task},
            tool_permissions=("workspace-write",),
            environment_identity=args.environment_identity,
            budget={
                "verification_timeout_seconds": 600,
                "agent_timeout_seconds": codex_timeout_seconds,
            },
        ),
    )
