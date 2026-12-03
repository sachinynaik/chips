from __future__ import annotations

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from psycopg import sql as sql_module

from chips.compiler.brief_hypothesis_repository import BriefHypothesisRepository


def test_get_returns_the_durable_hypothesis_payload_with_tenant_scope() -> None:
    conn = MagicMock()
    payload = {"hypothesis_id": "h1", "claim": "race condition"}
    conn.execute.return_value.fetchone.return_value = (payload,)
    brief_id = uuid4()

    result = BriefHypothesisRepository(conn).get(
        brief_id=brief_id,
        hypothesis_id="h1",
        tenant_id="tenant-x",
    )

    assert result == payload
    query, params = conn.execute.call_args.args
    assert isinstance(query, sql_module.Composable)
    assert params == (str(brief_id), "h1", "tenant-x")


def test_get_returns_none_when_the_hypothesis_does_not_exist() -> None:
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None

    assert BriefHypothesisRepository(conn).get(
        brief_id=uuid4(), hypothesis_id="h1"
    ) is None


def test_exists_uses_a_composable_scoped_query() -> None:
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (1,)
    brief_id = uuid4()

    assert BriefHypothesisRepository(conn).exists(
        brief_id=brief_id,
        hypothesis_id="h1",
        tenant_id="tenant-x",
    )

    query, params = conn.execute.call_args.args
    assert isinstance(query, sql_module.Composable)
    assert params == (str(brief_id), "h1", "tenant-x")


def test_get_rejects_non_object_payloads() -> None:
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (["not", "an", "object"],)

    with pytest.raises(ValueError, match="payload"):
        BriefHypothesisRepository(conn).get(brief_id=uuid4(), hypothesis_id="h1")
