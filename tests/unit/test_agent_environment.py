"""E5: the agent under evaluation must not reach CHIPS or the evaluator's databases."""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from chips.evaluation.agent_environment import (
    AgentIsolationError,
    agent_environment,
    assert_codex_config_cannot_reach_chips,
)


def test_agent_environment_drops_evaluator_state_and_keeps_the_rest():
    source = {
        "PATH": "/bin", "OPENAI_API_KEY": "k", "HOME": "/h",
        "CHIPS_DB_URL": "postgresql://x", "CHIPS_REPO_ROOT": "/r", "DATABASE_URL": "postgresql://y",
        "PGPASSWORD": "p", "OLLAMA_BASE_URL": "http://o", "CHIPS_TEST_DB_URL": "postgresql://t",
        "MY_DB_URL": "postgresql://z",
    }
    assert agent_environment(source) == {
        "PATH": "/bin", "OPENAI_API_KEY": "k", "HOME": "/h", "G2S2_CLI_PID": agent_environment(source)["G2S2_CLI_PID"],
    }


def _codex_home(tmp_path: Path, text: str) -> Path:
    home = tmp_path / uuid.uuid4().hex
    home.mkdir(parents=True)
    (home / "config.toml").write_text(text, encoding="utf-8")
    return home


def test_codex_config_with_a_chips_mcp_server_is_refused(tmp_path):
    home = _codex_home(tmp_path, '[mcp_servers.cortex]\ncommand = "uv"\nargs = ["run", "python", "-m", "chips.mcp.bus"]\n')
    with pytest.raises(AgentIsolationError, match="cortex"):
        assert_codex_config_cannot_reach_chips(home)


def test_codex_config_without_chips_servers_is_allowed(tmp_path):
    home = _codex_home(tmp_path, '[mcp_servers.docs]\ncommand = "docs-server"\n\n[model]\nname = "x"\n')
    assert_codex_config_cannot_reach_chips(home)


def test_missing_codex_config_is_allowed(tmp_path):
    home = tmp_path / uuid.uuid4().hex
    home.mkdir(parents=True)
    assert_codex_config_cannot_reach_chips(home)


def test_unreadable_codex_config_fails_closed(tmp_path):
    home = _codex_home(tmp_path, "this is = = not toml")
    with pytest.raises(AgentIsolationError, match="cannot be parsed"):
        assert_codex_config_cannot_reach_chips(home)


def test_codex_runners_use_the_filtered_environment(monkeypatch):
    import subprocess

    from chips.evaluation import codex_exec_runner, forward_fail_fast

    monkeypatch.setenv("CHIPS_DB_URL", "postgresql://leak")
    seen: list[dict] = []

    def fake_run(*args, **kwargs):
        seen.append(kwargs["env"])
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(codex_exec_runner.subprocess, "run", fake_run)
    codex_exec_runner._run_codex_process(["codex"], "p", Path("."))

    class FakePopen:
        def __init__(self, *args, **kwargs):
            seen.append(kwargs["env"])
            self.returncode = 0

        def communicate(self, *args, **kwargs):
            return "", ""

        def poll(self):
            return 0

    monkeypatch.setattr(forward_fail_fast.subprocess, "Popen", FakePopen)
    forward_fail_fast.run_bounded_process(["codex"], "p", Path("."), timeout_seconds=5)

    assert len(seen) == 2
    assert all("CHIPS_DB_URL" not in env for env in seen)


def test_codex_session_creation_runs_the_isolation_check():
    from chips.evaluation.codex_exec_runner import CodexExecConfig, create_codex_forward_arm_session

    def refuse() -> None:
        raise AgentIsolationError("cortex")

    with pytest.raises(AgentIsolationError, match="cortex"):
        create_codex_forward_arm_session(
            object(),  # type: ignore[arg-type]
            config=CodexExecConfig(command=("codex",)),
            verify=lambda *a, **k: None,  # type: ignore[arg-type]
            check_isolation=refuse,
        )
