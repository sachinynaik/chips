from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from chips.evaluation.forward import ForwardTask
from chips.evaluation.codex_exec_runner import CodexProcessOutput
from chips.evaluation.execution import AgentExecution
from chips.evaluation.forward_execution import ForwardAgentInput, ForwardArmRequest, ForwardArmSession
from chips.evaluation.forward_launch import run_frozen_forward_pilot
from chips.evaluation.runtime import ReplayRuntimeConfig
from chips.evaluation.forward_launch import make_evaluator_session_factory


def test_launcher_passes_frozen_callbacks_to_generic_orchestration(tmp_path: Path) -> None:
    task = ForwardTask(
        "forward-launch",
        "Launch a frozen pilot.",
        "a" * 40,
        "contract:forward-launch",
        "feature",
        ("contract:forward-launch",),
    )
    captured: dict[str, Any] = {}

    def dispatch(task_: ForwardTask, **kwargs: Any) -> object:
        captured.update(kwargs)
        assert task_ is task
        return object()

    result = run_frozen_forward_pilot(
        task,
        repository=tmp_path / "source",
        baseline_worktree_root=tmp_path / "baselines",
        arm_worktree_root=tmp_path / "arms",
        runtime_config=ReplayRuntimeConfig(
            database_url="postgresql://example/chips_replay_forward_launch",
            repository_id="21c77b12-5231-4153-a4cd-9b80ce8a7059",
        ),
        tenant_id="evaluator",
        environment={"CHIPS_EMBEDDING_PROVIDER": "e5"},
        daemon_kwargs={"poll_interval": 60},
        connection_factory=cast(Any, object()),
        resolve_persisted_brief=cast(Any, object()),
        session_factory=cast(Any, object()),
        observe_changed_paths=cast(Any, object()),
        dispatch_pilot=dispatch,
        run_orchestration=lambda task_, **kwargs: (captured.update(kwargs), "launched")[1],
    )

    assert result == "launched"
    assert captured["prepare_persisted_brief"] is not None
    assert captured["provision_evidence"] is not None
    assert captured["runtime_config"].database_url.endswith("forward_launch")


def test_evaluator_session_factory_binds_every_arm_to_one_verifier_and_artifact_writer(tmp_path: Path) -> None:
    task = ForwardTask(
        "forward-launch-trace",
        "Persist a forward trace.",
        "a" * 40,
        "contract:forward-launch-trace",
        "feature",
        ("contract:forward-launch-trace",),
    )
    request = ForwardArmRequest(task, "baseline", tmp_path, None)
    verifier_calls: list[tuple[Path, tuple[str, ...]]] = []
    created: list[object] = []
    traces: list[tuple[str, str, str, dict[str, object]]] = []

    class ArtifactWriter:
        def capture(self, tenant_id, artifact_id, source_kind, payload):
            traces.append((tenant_id, artifact_id, source_kind, payload))
            return True

    def create_session(request_, *, config, verify, capture_trace):
        created.extend((request_, config))
        verify(tmp_path, ("src/chips/example.py",))
        assert capture_trace(
            request_,
            ForwardAgentInput(request_.task, tmp_path, None),
            CodexProcessOutput('{"type":"turn.completed"}', 0),
            "normal task prompt",
            AgentExecution(1, 0.5, True),
        ).startswith("forward-agent-trace:")
        return cast(ForwardArmSession, object())

    factory = make_evaluator_session_factory(
        codex_config=cast(Any, object()),
        verification_plan=SimpleNamespace(execution_plan=SimpleNamespace(tenant_id="evaluator")),
        artifact_writer=ArtifactWriter(),
        create_session=create_session,
        execute_verification=lambda plan, *, worktree, changed_paths, artifact_writer: (
            verifier_calls.append((worktree, tuple(changed_paths))), object()
        ),
    )

    assert factory(request) is not None
    assert created == [request, created[1]]
    assert verifier_calls == [(tmp_path, ("src/chips/example.py",))]
    assert traces[0][0] == "evaluator"
    assert traces[0][2] == "forward_agent_trace"
    assert traces[0][3]["prompt"] == "normal task prompt"
    assert traces[0][3]["raw_jsonl"] == '{"type":"turn.completed"}'
