from __future__ import annotations

import hashlib
import json
from unittest.mock import MagicMock

import pytest

from chips.verifier.artifact_repository import (
    ArtifactIdentityCollisionError,
    VerificationArtifactRepository,
)


def _canonical(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _row(*, source_kind: str = "test", payload: dict | None = None) -> tuple:
    value = payload or {"result": "passed"}
    canonical = _canonical(value)
    return (source_kind, value, hashlib.sha256(canonical.encode("utf-8")).hexdigest())


def test_capture_is_idempotent_and_resolution_is_tenant_scoped():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = _row(
        source_kind="test", payload={"result": "passed"}
    )
    repository = VerificationArtifactRepository(conn)

    assert repository.capture("tenant-a", "artifact-1", "test", {"result": "passed"}) is False
    assert repository.resolve("tenant-a", "artifact-1") == {"result": "passed"}
    resolve_sql = conn.execute.call_args.args[0]
    assert "cortex_verification_artifacts" in resolve_sql
    assert "tenant_id = %s" in resolve_sql


def test_capture_rejects_identity_collision_with_different_content():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = _row(payload={"value": 1})
    repository = VerificationArtifactRepository(conn)

    # Same source kind as the stored row, so only the content comparison can reject it.
    with pytest.raises(ArtifactIdentityCollisionError):
        repository.capture("tenant-a", "artifact-1", "test", {"value": 2})


def test_capture_rejects_identity_collision_with_different_source_kind():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = _row(
        source_kind="provider-a", payload={"value": 1}
    )
    repository = VerificationArtifactRepository(conn)

    with pytest.raises(ArtifactIdentityCollisionError):
        repository.capture("tenant-a", "artifact-1", "provider-b", {"value": 1})


def test_resolve_fails_closed_when_stored_payload_hash_is_invalid():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (
        "test",
        {"result": "passed"},
        "0" * 64,
    )

    with pytest.raises(RuntimeError, match="content hash"):
        VerificationArtifactRepository(conn).resolve("tenant-a", "artifact-1")


def test_resolve_fails_closed_when_stored_source_kind_is_invalid():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (
        " ",
        {"result": "passed"},
        hashlib.sha256(_canonical({"result": "passed"}).encode("utf-8")).hexdigest(),
    )

    with pytest.raises(RuntimeError, match="source kind"):
        VerificationArtifactRepository(conn).resolve("tenant-a", "artifact-1")


@pytest.mark.parametrize(
    ("tenant_id", "artifact_id", "source_kind", "payload"),
    [
        (" ", "artifact", "provider", {}),
        ("tenant", " ", "provider", {}),
        ("tenant", "artifact", " ", {}),
        ("tenant", "artifact", "provider", []),
    ],
)
def test_capture_rejects_malformed_input_before_database_access(
    tenant_id, artifact_id, source_kind, payload
):
    conn = MagicMock()
    repository = VerificationArtifactRepository(conn)

    with pytest.raises(ValueError):
        repository.capture(tenant_id, artifact_id, source_kind, payload)

    conn.execute.assert_not_called()


def test_capture_uses_canonical_lossless_json_and_hash():
    conn = MagicMock()
    select_none = MagicMock()
    select_none.fetchone.return_value = None
    insert = MagicMock()
    insert.fetchone.return_value = ("artifact",)
    conn.execute.side_effect = [select_none, insert]

    created = VerificationArtifactRepository(conn).capture(
        "tenant", "artifact", "provider", {"b": 1, "a": "value"}
    )

    assert created is True
    insert_sql, params = conn.execute.call_args_list[1].args
    assert "INSERT INTO cortex_verification_artifacts" in insert_sql
    assert "%s::jsonb" in insert_sql
    assert json.loads(params[3]) == {"a": "value", "b": 1}
    assert params[4] == hashlib.sha256(_canonical({"a": "value", "b": 1}).encode("utf-8")).hexdigest()
    conn.commit.assert_called_once_with()


def test_capture_race_reloads_and_accepts_same_immutable_artifact():
    conn = MagicMock()
    select_none = MagicMock()
    select_none.fetchone.return_value = None
    conflict = MagicMock()
    conflict.fetchone.return_value = None
    reselect = MagicMock()
    reselect.fetchone.return_value = _row(payload={"value": 1})
    conn.execute.side_effect = [select_none, conflict, reselect]

    created = VerificationArtifactRepository(conn).capture(
        "tenant-a", "artifact-1", "test", {"value": 1}
    )

    assert created is False
    conn.commit.assert_not_called()
