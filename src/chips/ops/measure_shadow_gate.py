"""Read-only operator command for shadow-gate error measurement."""

from __future__ import annotations

from dataclasses import asdict
import json
import os

import psycopg

from chips.verifier.shadow_gate_metrics import ShadowGateMetrics, measure_shadow_gate
from chips.verifier.shadow_gate_review_repository import ShadowGateReviewRepository


def measure_shadow_gate_for_tenant(database_url: str, *, tenant_id: str) -> ShadowGateMetrics:
    """Load durable adjudications and calculate read-only shadow-gate metrics."""
    connection = psycopg.connect(database_url)
    try:
        adjudications = ShadowGateReviewRepository(connection).adjudications(tenant_id=tenant_id)
        return measure_shadow_gate(adjudications)
    finally:
        connection.close()


def main() -> None:
    tenant_id = os.environ["CHIPS_SHADOW_GATE_TENANT_ID"]
    metrics = measure_shadow_gate_for_tenant(os.environ["CHIPS_DB_URL"], tenant_id=tenant_id)
    print(json.dumps(asdict(metrics), sort_keys=True))
