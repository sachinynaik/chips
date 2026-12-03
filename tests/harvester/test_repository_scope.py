from __future__ import annotations

from uuid import UUID

import pytest

from chips.harvester.repository_scope import RepositoryScope, repository_scope_from_environment


def test_repository_scope_requires_a_canonical_uuid() -> None:
    scope = RepositoryScope.from_values(
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        tenant_id="tenant-a",
    )

    assert scope.repository_id == UUID("81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa")
    assert scope.tenant_id == "tenant-a"


@pytest.mark.parametrize("repository_id", ["", "not-a-uuid", "81D0AD2C-CC75-4A20-BF17-CF6F1E7D22AA"])
def test_repository_scope_rejects_noncanonical_ids(repository_id: str) -> None:
    with pytest.raises(ValueError, match="canonical UUID"):
        RepositoryScope.from_values(repository_id=repository_id, tenant_id=None)


def test_repository_scope_rejects_blank_tenant_id() -> None:
    with pytest.raises(ValueError, match="tenant_id must not be blank"):
        RepositoryScope.from_values(
            repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
            tenant_id="  ",
        )


def test_repository_scope_allows_unscoped_single_tenant_development() -> None:
    scope = RepositoryScope.from_values(
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        tenant_id=None,
    )

    assert scope.tenant_id is None


def test_repository_scope_reads_immutable_identity_from_environment() -> None:
    scope = repository_scope_from_environment(
        {
            "CHIPS_REPOSITORY_ID": "81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
            "CHIPS_TENANT_ID": "tenant-a",
        }
    )

    assert str(scope.repository_id) == "81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa"
    assert scope.tenant_id == "tenant-a"


def test_repository_scope_requires_identity_when_tenant_environment_is_set() -> None:
    with pytest.raises(ValueError, match="CHIPS_REPOSITORY_ID"):
        repository_scope_from_environment({"CHIPS_TENANT_ID": "tenant-a"})
