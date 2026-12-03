"""Append-only, lossless storage for externally observed verifier artifacts."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

import psycopg


class ArtifactIdentityCollisionError(ValueError):
    """Raised when an artifact identity has already captured different data."""


class VerificationArtifactRepository:
    """Store immutable external artifacts and resolve them tenant-locally."""

    def __init__(self, connection: psycopg.Connection[tuple[Any, ...]]) -> None:
        self._connection = connection

    def capture(
        self,
        tenant_id: str,
        artifact_id: str,
        source_kind: str,
        payload: Mapping[str, Any],
    ) -> bool:
        """Persist an artifact or accept an exact immutable retry."""
        self._validate_identity(tenant_id, artifact_id, source_kind)
        payload_json = self._canonical_payload(payload)
        content_hash = self._content_hash(payload_json)

        existing = self._get_row(tenant_id, artifact_id)
        if existing is not None:
            self._assert_same_artifact(
                tenant_id, artifact_id, source_kind, payload_json, content_hash, existing
            )
            return False

        inserted = self._connection.execute(
            """
            INSERT INTO cortex_verification_artifacts
                (tenant_id, artifact_id, source_kind, payload, content_hash)
            VALUES (%s, %s, %s, %s::jsonb, %s)
            ON CONFLICT (tenant_id, artifact_id) DO NOTHING
            RETURNING artifact_id
            """,
            (tenant_id, artifact_id, source_kind, payload_json, content_hash),
        ).fetchone()
        if inserted is not None:
            self._connection.commit()
            return True

        existing = self._get_row(tenant_id, artifact_id)
        if existing is None:
            raise RuntimeError(
                "verification artifact insert conflicted but no immutable row was found"
            )
        self._assert_same_artifact(
            tenant_id, artifact_id, source_kind, payload_json, content_hash, existing
        )
        return False

    def resolve(self, tenant_id: str, artifact_id: str) -> dict[str, Any] | None:
        """Return the lossless JSON object only within the requesting tenant."""
        self._validate_nonblank("tenant_id", tenant_id)
        self._validate_nonblank("artifact_id", artifact_id)
        row = self._get_row(tenant_id, artifact_id)
        if row is None:
            return None
        source_kind, payload, content_hash = row
        if not isinstance(source_kind, str) or not source_kind.strip():
            raise RuntimeError("stored verification artifact source kind is invalid")
        if not isinstance(payload, dict):
            raise RuntimeError("stored verification artifact payload is not a JSON object")
        if self._content_hash(self._canonical_payload(payload)) != content_hash:
            raise RuntimeError("stored verification artifact content hash is invalid")
        return payload

    def _get_row(self, tenant_id: str, artifact_id: str) -> tuple[str, object, str] | None:
        return self._connection.execute(
            """
            SELECT source_kind, payload, content_hash
            FROM cortex_verification_artifacts
            WHERE tenant_id = %s AND artifact_id = %s
            """,
            (tenant_id, artifact_id),
        ).fetchone()

    @staticmethod
    def _assert_same_artifact(
        tenant_id: str,
        artifact_id: str,
        source_kind: str,
        payload_json: str,
        content_hash: str,
        existing: tuple[str, object, str],
    ) -> None:
        existing_source_kind, existing_payload, existing_hash = existing
        if (
            existing_source_kind != source_kind
            or existing_hash != content_hash
            or VerificationArtifactRepository._canonical_payload(existing_payload) != payload_json
        ):
            raise ArtifactIdentityCollisionError(
                f"artifact identity already exists: {tenant_id}/{artifact_id}"
            )

    @staticmethod
    def _validate_identity(tenant_id: str, artifact_id: str, source_kind: str) -> None:
        VerificationArtifactRepository._validate_nonblank("tenant_id", tenant_id)
        VerificationArtifactRepository._validate_nonblank("artifact_id", artifact_id)
        VerificationArtifactRepository._validate_nonblank("source_kind", source_kind)

    @staticmethod
    def _validate_nonblank(name: str, value: str) -> None:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a nonblank string")

    @staticmethod
    def _canonical_payload(payload: object) -> str:
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a JSON object")
        try:
            return json.dumps(
                dict(payload),
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
                allow_nan=False,
            )
        except (TypeError, ValueError) as error:
            raise ValueError("payload must be JSON serializable") from error

    @staticmethod
    def _content_hash(payload_json: str) -> str:
        return hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
