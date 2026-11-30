"""Fail-closed reads of persisted, lossless context brief snapshots."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, Mapping
from uuid import UUID

import psycopg

from chips.compiler.brief_snapshot import context_brief_from_snapshot
from chips.compiler.models import ContextBrief


class BriefSnapshotUnavailableError(RuntimeError):
    """Raised when a requested brief cannot be resolved from its snapshot."""


_COMMIT_SHA = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True, slots=True)
class ForwardBriefSnapshot:
    """A lossless brief snapshot plus compiler provenance for a forward pilot."""

    brief: ContextBrief
    compiler_revision: str


class BriefSnapshotRepository:
    """Resolve only the complete snapshot persisted alongside a context brief."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self._connection = connection

    def has_snapshot_for_tenant(self, brief_id: UUID, tenant_id: str | None) -> bool:
        """Report whether any persisted snapshot exists without decoding or mutating it."""
        if tenant_id is None:
            statement = (
                "SELECT brief_snapshot IS NOT NULL FROM cortex_briefs "
                "WHERE brief_id = %s AND tenant_id IS NULL"
            )
            parameters: tuple[str, ...] = (str(brief_id),)
        else:
            statement = (
                "SELECT brief_snapshot IS NOT NULL FROM cortex_briefs "
                "WHERE brief_id = %s AND tenant_id = %s"
            )
            parameters = (str(brief_id), tenant_id)
        row = self._connection.execute(statement, parameters).fetchone()
        return row is not None and row[0] is True

    def get_for_tenant(self, brief_id: UUID, tenant_id: str | None) -> ContextBrief:
        if tenant_id is None:
            statement = (
                "SELECT brief_snapshot FROM cortex_briefs "
                "WHERE brief_id = %s AND tenant_id IS NULL"
            )
            parameters: tuple[str, ...] = (str(brief_id),)
        else:
            statement = (
                "SELECT brief_snapshot FROM cortex_briefs "
                "WHERE brief_id = %s AND tenant_id = %s"
            )
            parameters = (str(brief_id), tenant_id)

        row = self._connection.execute(statement, parameters).fetchone()
        if row is None or row[0] is None:
            raise BriefSnapshotUnavailableError("persisted context brief snapshot is unavailable")

        try:
            brief = context_brief_from_snapshot(row[0])
        except ValueError as exc:
            raise BriefSnapshotUnavailableError(
                "persisted context brief snapshot is malformed"
            ) from exc

        if brief.brief_id != brief_id:
            raise BriefSnapshotUnavailableError(
                "persisted context brief snapshot has mismatched brief identity"
            )
        if brief.tenant_id != tenant_id:
            raise BriefSnapshotUnavailableError(
                "persisted context brief snapshot has mismatched tenant identity"
            )
        return brief

    def get_forward_for_tenant(
        self, brief_id: UUID, tenant_id: str | None
    ) -> ForwardBriefSnapshot:
        """Resolve a forward-pilot brief only with durable compiler provenance."""
        if tenant_id is None:
            statement = (
                "SELECT brief_snapshot, forward_compiler_revision FROM cortex_briefs "
                "WHERE brief_id = %s AND tenant_id IS NULL"
            )
            parameters: tuple[str, ...] = (str(brief_id),)
        else:
            statement = (
                "SELECT brief_snapshot, forward_compiler_revision FROM cortex_briefs "
                "WHERE brief_id = %s AND tenant_id = %s"
            )
            parameters = (str(brief_id), tenant_id)

        row = self._connection.execute(statement, parameters).fetchone()
        if row is None or row[0] is None:
            raise BriefSnapshotUnavailableError("persisted context brief snapshot is unavailable")
        compiler_revision = row[1]
        if not isinstance(compiler_revision, str) or _COMMIT_SHA.fullmatch(compiler_revision) is None:
            raise BriefSnapshotUnavailableError("persisted context brief compiler provenance is unavailable")

        brief = self._decode_for_tenant(row[0], brief_id, tenant_id)
        return ForwardBriefSnapshot(brief=brief, compiler_revision=compiler_revision)

    def record_forward_compiler_revision(
        self, brief_id: UUID, tenant_id: str | None, compiler_revision: str
    ) -> None:
        """Attach one observed compiler SHA without allowing later replacement."""
        if _COMMIT_SHA.fullmatch(compiler_revision) is None:
            raise ValueError("forward compiler_revision must be a full lowercase commit SHA")
        if tenant_id is None:
            statement = (
                "UPDATE cortex_briefs SET forward_compiler_revision = "
                "COALESCE(forward_compiler_revision, %s) "
                "WHERE brief_id = %s AND tenant_id IS NULL AND brief_snapshot IS NOT NULL "
                "AND (forward_compiler_revision IS NULL OR forward_compiler_revision = %s) "
                "RETURNING forward_compiler_revision"
            )
            parameters: tuple[str, ...] = (compiler_revision, str(brief_id), compiler_revision)
        else:
            statement = (
                "UPDATE cortex_briefs SET forward_compiler_revision = "
                "COALESCE(forward_compiler_revision, %s) "
                "WHERE brief_id = %s AND tenant_id = %s AND brief_snapshot IS NOT NULL "
                "AND (forward_compiler_revision IS NULL OR forward_compiler_revision = %s) "
                "RETURNING forward_compiler_revision"
            )
            parameters = (compiler_revision, str(brief_id), tenant_id, compiler_revision)

        row = self._connection.execute(statement, parameters).fetchone()
        if row is None or row[0] != compiler_revision:
            raise BriefSnapshotUnavailableError(
                "forward compiler provenance cannot be recorded for this persisted brief"
            )
        self._connection.commit()

    def materialize_legacy_snapshot(
        self, brief_id: UUID, tenant_id: str | None, snapshot: Mapping[str, Any]
    ) -> None:
        """Persist an evaluator-derived v1 snapshot from an actual frozen brief."""
        brief = self._decode_for_tenant(snapshot, brief_id, tenant_id)
        if brief.brief_id != brief_id:
            raise BriefSnapshotUnavailableError("legacy snapshot has mismatched brief identity")
        if tenant_id is None:
            statement = (
                "UPDATE cortex_briefs SET brief_snapshot = %s::jsonb "
                "WHERE brief_id = %s AND tenant_id IS NULL AND brief_snapshot IS NULL RETURNING brief_id"
            )
            parameters = (json.dumps(snapshot, sort_keys=True), str(brief_id))
        else:
            statement = (
                "UPDATE cortex_briefs SET brief_snapshot = %s::jsonb "
                "WHERE brief_id = %s AND tenant_id = %s AND brief_snapshot IS NULL RETURNING brief_id"
            )
            parameters = (json.dumps(snapshot, sort_keys=True), str(brief_id), tenant_id)
        row = self._connection.execute(statement, parameters).fetchone()
        if row is None:
            raise BriefSnapshotUnavailableError("legacy snapshot cannot be materialized for persisted brief")
        self._connection.commit()


    def replace_evaluator_snapshot(
        self, brief_id: UUID, tenant_id: str | None, snapshot: Mapping[str, Any]
    ) -> None:
        """Replace one evaluator-owned snapshot after validating its immutable identity."""
        brief = self._decode_for_tenant(snapshot, brief_id, tenant_id)
        if brief.brief_id != brief_id:
            raise BriefSnapshotUnavailableError("evaluator snapshot has mismatched brief identity")
        if tenant_id is None:
            statement = (
                "UPDATE cortex_briefs SET brief_snapshot = %s::jsonb "
                "WHERE brief_id = %s AND tenant_id IS NULL RETURNING brief_id"
            )
            parameters = (json.dumps(snapshot, sort_keys=True), str(brief_id))
        else:
            statement = (
                "UPDATE cortex_briefs SET brief_snapshot = %s::jsonb "
                "WHERE brief_id = %s AND tenant_id = %s RETURNING brief_id"
            )
            parameters = (json.dumps(snapshot, sort_keys=True), str(brief_id), tenant_id)
        row = self._connection.execute(statement, parameters).fetchone()
        if row is None:
            raise BriefSnapshotUnavailableError("evaluator snapshot cannot be persisted")
        self._connection.commit()

    @staticmethod
    def _decode_for_tenant(
        snapshot: object, brief_id: UUID, tenant_id: str | None
    ) -> ContextBrief:
        if not isinstance(snapshot, Mapping):
            raise BriefSnapshotUnavailableError("persisted context brief snapshot is malformed")
        try:
            brief = context_brief_from_snapshot(snapshot)
        except ValueError as exc:
            raise BriefSnapshotUnavailableError(
                "persisted context brief snapshot is malformed"
            ) from exc

        if brief.brief_id != brief_id:
            raise BriefSnapshotUnavailableError(
                "persisted context brief snapshot has mismatched brief identity"
            )
        if brief.tenant_id != tenant_id:
            raise BriefSnapshotUnavailableError(
                "persisted context brief snapshot has mismatched tenant identity"
            )
        return brief
