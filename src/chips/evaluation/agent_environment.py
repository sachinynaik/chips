"""Isolate the agent under evaluation from CHIPS and the evaluator's state (E5).

A forward evaluation compares an arm that receives a frozen CHIPS brief in its
prompt with a baseline arm that receives nothing. If the agent process inherits
the evaluator's environment (``CHIPS_DB_URL``, ``DATABASE_URL``, …) or a Codex
config that registers a CHIPS MCP server, the baseline arm can reach CHIPS and
the comparison is contaminated.
"""
from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path

_DROP_PREFIXES = ("CHIPS_", "PG", "OLLAMA_")
_DROP_EXACT = frozenset({"DATABASE_URL"})


class AgentIsolationError(RuntimeError):
    """The agent process could reach CHIPS or evaluator state."""


def _is_evaluator_state(key: str) -> bool:
    upper = key.upper()
    return (
        upper in _DROP_EXACT
        or upper.startswith(_DROP_PREFIXES)
        or upper.endswith("DB_URL")
    )


def agent_environment(source: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return the evaluator environment minus every CHIPS / database variable.

    A deny-list, not an allow-list: Codex needs its own auth, proxy and PATH
    variables, which differ by machine.
    """
    environment = {
        key: value
        for key, value in (os.environ if source is None else source).items()
        if not _is_evaluator_state(key)
    }
    environment.setdefault("G2S2_CLI_PID", str(os.getpid()))
    return environment


def _codex_home(source: Mapping[str, str] | None = None) -> Path:
    env = os.environ if source is None else source
    configured = env.get("CODEX_HOME")
    return Path(configured) if configured else Path.home() / ".codex"


def assert_codex_config_cannot_reach_chips(codex_home: Path | None = None) -> None:
    """Refuse to run an arm whose Codex config registers a CHIPS MCP server.

    Codex loads MCP servers from ``config.toml``; an agent with a CHIPS server
    could fetch briefs in the baseline arm. A config that cannot be parsed
    fails closed.
    """
    path = (codex_home or _codex_home()) / "config.toml"
    if not path.is_file():
        return
    try:
        config = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise AgentIsolationError(f"Codex config cannot be parsed: {path}") from error
    servers = config.get("mcp_servers") or {}
    if not isinstance(servers, dict):
        raise AgentIsolationError(f"Codex config mcp_servers is not a table: {path}")
    offending = sorted(
        name for name, server in servers.items()
        if "chips" in repr(server).lower() or "chips" in str(name).lower()
    )
    if offending:
        raise AgentIsolationError(
            "Codex config registers MCP servers that can reach CHIPS: "
            + ", ".join(offending)
            + f" ({path}). Point CODEX_HOME at an isolated config for evaluation."
        )
