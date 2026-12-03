from __future__ import annotations

from unittest.mock import MagicMock

import pytest


def test_health_module_get_harvester_health_delegates_and_closes_connection(monkeypatch):
    from chips.mcp.modules.health import HealthModule

    conn = MagicMock()
    payload = {"generated_at": "2026-08-09T12:00:00+00:00", "harvester": {"status": "live"}}

    monkeypatch.setattr(
        "chips.mcp.modules.health._get_harvester_health",
        lambda value: payload if value is conn else None,
    )

    module = HealthModule(conn_factory=lambda: conn)

    assert module.get_harvester_health() == payload
    conn.close.assert_called_once_with()


def test_health_module_get_harvester_health_requires_connection_factory():
    from chips.mcp.modules.health import HealthModule

    module = HealthModule()

    with pytest.raises(RuntimeError, match="database connection"):
        module.get_harvester_health()
