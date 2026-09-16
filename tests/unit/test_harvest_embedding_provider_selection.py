from __future__ import annotations

from unittest.mock import Mock, call

import pytest

from chips.ops import harvest


def _patch_successful_construction(monkeypatch: pytest.MonkeyPatch) -> tuple[Mock, Mock, Mock, object, object, object]:
    primary_connection = object()
    heartbeat_connection = object()
    provider = object()
    status_repository = object()
    daemon = object()
    connect = Mock(side_effect=[primary_connection, heartbeat_connection])
    factory = Mock(return_value=provider)
    daemon_factory = Mock(return_value=daemon)
    monkeypatch.setattr(harvest.psycopg, "connect", connect)
    monkeypatch.setattr(harvest, "create_embedding_provider", factory, raising=False)
    monkeypatch.setattr(
        harvest, "HarvesterStatusRepository", Mock(return_value=status_repository)
    )
    monkeypatch.setattr(harvest, "HarvesterDaemon", daemon_factory)
    return connect, factory, daemon_factory, primary_connection, heartbeat_connection, daemon


def test_build_daemon_uses_factory_with_legacy_ollama_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment = {"CHIPS_EMBEDDING_PROVIDER": "ollama"}
    monkeypatch.setattr(harvest.os, "environ", environment)
    connect, factory, daemon_factory, primary_connection, heartbeat_connection, daemon = (
        _patch_successful_construction(monkeypatch)
    )

    actual = harvest.build_daemon(
        "postgresql://db", "C:/repo", "http://caller-ollama", "caller-model", poll_interval=17
    )

    assert actual is daemon
    assert factory.mock_calls == [
        call(
            environment={
                "CHIPS_EMBEDDING_PROVIDER": "ollama",
                "OLLAMA_BASE_URL": "http://caller-ollama",
                "OLLAMA_MODEL": "caller-model",
            }
        )
    ]
    assert environment == {"CHIPS_EMBEDDING_PROVIDER": "ollama"}
    assert connect.mock_calls == [call("postgresql://db"), call("postgresql://db")]
    daemon_factory.assert_called_once()
    assert daemon_factory.call_args.args[:3] == (primary_connection, factory.return_value, "C:/repo")
    assert daemon_factory.call_args.kwargs["poll_interval"] == 17
    assert daemon_factory.call_args.kwargs["heartbeat_status_repository"] is not heartbeat_connection


def test_e5_environment_reaches_factory_without_legacy_replacement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment = {
        "CHIPS_EMBEDDING_PROVIDER": "e5",
        "CHIPS_E5_BASE_URL": "http://e5.local",
        "CHIPS_E5_MODEL": "intfloat/multilingual-e5-base",
        "CHIPS_E5_VERSION": "v2",
        "CHIPS_E5_DIMENSIONS": "768",
    }
    monkeypatch.setattr(harvest.os, "environ", environment)
    _, factory, _, _, _, _ = _patch_successful_construction(monkeypatch)

    harvest.build_daemon(
        "postgresql://db", "C:/repo", "http://caller-ollama", "caller-model"
    )

    assert factory.mock_calls == [call(environment=environment)]
    assert factory.call_args.kwargs["environment"] is not environment


def test_explicit_e5_environment_overrides_ambient_ollama_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ambient_environment = {
        "CHIPS_EMBEDDING_PROVIDER": "ollama",
        "OLLAMA_BASE_URL": "http://ambient-ollama",
        "OLLAMA_MODEL": "ambient-model",
    }
    explicit_environment = {
        "CHIPS_EMBEDDING_PROVIDER": "e5",
        "CHIPS_E5_BASE_URL": "http://e5.local",
        "CHIPS_E5_MODEL": "intfloat/multilingual-e5-base",
        "CHIPS_E5_VERSION": "v1",
        "CHIPS_E5_DIMENSIONS": "768",
    }
    monkeypatch.setattr(harvest.os, "environ", ambient_environment)
    _, factory, _, _, _, _ = _patch_successful_construction(monkeypatch)

    harvest.build_daemon(
        "postgresql://db",
        "C:/repo",
        embedding_environment=explicit_environment,
    )

    assert factory.mock_calls == [call(environment=explicit_environment)]
    assert factory.call_args.kwargs["environment"] is not explicit_environment


def test_whitespace_and_case_normalized_e5_does_not_receive_legacy_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment = {
        "CHIPS_EMBEDDING_PROVIDER": " E5 ",
        "CHIPS_E5_BASE_URL": "http://e5.local",
        "CHIPS_E5_MODEL": "intfloat/multilingual-e5-base",
        "CHIPS_E5_VERSION": "v2",
        "CHIPS_E5_DIMENSIONS": "768",
    }
    monkeypatch.setattr(harvest.os, "environ", environment)
    _, factory, _, _, _, _ = _patch_successful_construction(monkeypatch)

    harvest.build_daemon(
        "postgresql://db", "C:/repo", "http://caller-ollama", "caller-model"
    )

    passed_environment = factory.call_args.kwargs["environment"]
    assert passed_environment == environment
    assert passed_environment is not environment
    assert "OLLAMA_BASE_URL" not in passed_environment
    assert "OLLAMA_MODEL" not in passed_environment


def test_unsupported_provider_failure_propagates_without_daemon_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(harvest.os, "environ", {"CHIPS_EMBEDDING_PROVIDER": "unsupported"})
    connect = Mock()
    status_repository = Mock()
    monkeypatch.setattr(harvest.psycopg, "connect", connect)
    factory = Mock(side_effect=ValueError("unsupported embedding provider"))
    daemon_factory = Mock()
    monkeypatch.setattr(harvest, "create_embedding_provider", factory, raising=False)
    monkeypatch.setattr(harvest, "HarvesterStatusRepository", status_repository)
    monkeypatch.setattr(harvest, "HarvesterDaemon", daemon_factory)

    with pytest.raises(ValueError, match="unsupported embedding provider"):
        harvest.build_daemon("postgresql://db", "C:/repo", "http://caller-ollama", "caller-model")

    factory.assert_called_once()
    connect.assert_not_called()
    status_repository.assert_not_called()
    daemon_factory.assert_not_called()
