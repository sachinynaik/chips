from __future__ import annotations

from uuid import uuid4

import pytest


pytestmark = pytest.mark.timeout(180)


def test_constraint_supersession_retires_predecessor_and_keeps_audit_history(conn):
    from chips.compiler.constraint_repository import ConstraintRepository

    tenant_id = str(uuid4())
    repository = ConstraintRepository(conn)
    predecessor_id = repository.add(
        scope_pattern="checkout",
        kind="known_issue",
        text="avoid legacy checkout lock workaround",
        reason="operator review found the workaround unsafe",
        source_kind="operator",
        source_ref="operator:checkout-lock-review",
        tenant_id=tenant_id,
    )
    replacement_id = repository.add(
        scope_pattern="checkout",
        kind="invariant",
        text="preserve checkout transaction lock ordering",
        reason="operator review established the transaction invariant",
        source_kind="operator",
        source_ref="operator:checkout-lock-review",
        tenant_id=tenant_id,
    )

    supersession_id = repository.supersede(
        superseded_constraint_id=predecessor_id,
        replacement_constraint_id=replacement_id,
        tenant_id=tenant_id,
        source_ref="operator:checkout-lock-review",
    )

    active = repository.for_scope("checkout", tenant_id=tenant_id)
    assert [constraint.id for constraint in active] == [replacement_id]
    audit_row = conn.execute(
        """
        SELECT superseded_constraint_id, replacement_constraint_id, tenant_id, source_ref
        FROM cortex_constraint_supersessions
        WHERE id = %s
        """,
        (supersession_id,),
    ).fetchone()
    assert audit_row == (
        predecessor_id,
        replacement_id,
        tenant_id,
        "operator:checkout-lock-review",
    )

    with pytest.raises(ValueError, match="active predecessor"):
        repository.supersede(
            superseded_constraint_id=predecessor_id,
            replacement_constraint_id=replacement_id,
            tenant_id=tenant_id,
            source_ref="operator:duplicate",
        )
