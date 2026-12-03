from __future__ import annotations

from unittest.mock import MagicMock, patch

from chips.verifier.shadow_gate_metrics import ShadowGateMetrics


def test_measure_shadow_gate_loads_tenant_adjudications_and_returns_metrics() -> None:
    connection = MagicMock()
    expected = ShadowGateMetrics(2, 1, 0, 1, 0, 3, 1, 0.0, 0.0)

    with (
        patch("chips.ops.measure_shadow_gate.psycopg.connect", return_value=connection),
        patch("chips.ops.measure_shadow_gate.ShadowGateReviewRepository") as repository,
        patch("chips.ops.measure_shadow_gate.measure_shadow_gate", return_value=expected),
    ):
        from chips.ops.measure_shadow_gate import measure_shadow_gate_for_tenant

        result = measure_shadow_gate_for_tenant("postgresql://chips", tenant_id="tenant-a")

    repository.return_value.adjudications.assert_called_once_with(tenant_id="tenant-a")
    assert result == expected
    connection.close.assert_called_once_with()
