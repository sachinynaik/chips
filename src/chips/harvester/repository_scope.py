"""Immutable identity for the single repository served by one harvester store."""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping
from uuid import UUID


@dataclass(frozen=True)
class RepositoryScope:
    """Stable repository identity with optional tenant context.

    Repository identity is supplied by configuration or a registry. It is never
    inferred from a mutable checkout path, remote URL, or the current HEAD.
    """

    repository_id: UUID
    tenant_id: str | None

    @classmethod
    def from_values(
        cls, *, repository_id: str, tenant_id: str | None
    ) -> "RepositoryScope":
        """Validate externally supplied scope values at the harvester boundary."""
        try:
            parsed_repository_id = UUID(repository_id)
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("repository_id must be a canonical UUID") from exc
        if str(parsed_repository_id) != repository_id:
            raise ValueError("repository_id must be a canonical UUID")
        if tenant_id is not None and not tenant_id.strip():
            raise ValueError("tenant_id must not be blank")
        return cls(repository_id=parsed_repository_id, tenant_id=tenant_id)


def repository_scope_from_environment(
    environment: Mapping[str, str] | None = None,
) -> RepositoryScope | None:
    """Read an explicit immutable repository identity from process configuration."""
    if environment is None:
        import os

        environment = os.environ
    repository_id = environment.get("CHIPS_REPOSITORY_ID")
    tenant_id = environment.get("CHIPS_TENANT_ID")
    if repository_id is None:
        if tenant_id is not None:
            raise ValueError("CHIPS_REPOSITORY_ID is required when CHIPS_TENANT_ID is set")
        return None
    return RepositoryScope.from_values(repository_id=repository_id, tenant_id=tenant_id)
