from __future__ import annotations

import json
import time
from collections import defaultdict

import psycopg
from psycopg import sql

from chips.compiler.learning_policy import DEFAULT_LEARNING_POLICY, LearningPolicy
from chips.compiler.verification import VerificationResult, is_chips_attested
from chips.observability.metrics import observe_learning_recompute


class BriefLearningService:
    _last_recompute_by_tenant: dict[str, float] = {}

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    @staticmethod
    def _tenant_key(tenant_id: str | None) -> str:
        return tenant_id or ""

    def maybe_recompute(
        self, tenant_id: str | None = None, min_interval_seconds: int = 300
    ) -> int:
        tenant_key = self._tenant_key(tenant_id)
        now = time.monotonic()
        last = self._last_recompute_by_tenant.get(tenant_key)
        if last is not None and now - last < min_interval_seconds:
            return 0
        updated = self.recompute(tenant_id=tenant_id)
        self._last_recompute_by_tenant[tenant_key] = now
        return updated

    def recompute(self, tenant_id: str | None = None) -> int:
        start = time.monotonic()
        rows = self._fetch_learning_rows(tenant_id=tenant_id)
        aggregates: dict[str, dict[str, float | int]] = defaultdict(
            lambda: {
                "adjustment": 0.0,
                "accepted_count": 0,
                "rejected_count": 0,
                "ignored_count": 0,
            }
        )
        for row in rows:
            (
                verification_payload,
                retrieved_memories_json,
                ranked_signals_json,
                hypothesis_payload_json,
                learning_policy_payload,
            ) = self._normalize_learning_row(row)
            # Owner ruling 2026-11-30: only CHIPS-attested verification may feed
            # learning; agent-claimed results (and legacy string rows) never do.
            if not self._is_attested_acceptance(verification_payload):
                continue
            policy = self._learning_policy(learning_policy_payload)
            retrieved_memories = self._load_json_list(retrieved_memories_json)
            ranked_signals = self._load_json_list(ranked_signals_json)
            cited_memory_ids = self._cited_memory_ids_from_payload(
                hypothesis_payload_json
            )
            if cited_memory_ids:
                retrieved_memories = [
                    memory
                    for memory in retrieved_memories
                    if str(memory.get("id", "")) in cited_memory_ids
                ]

            memory_scores = {
                str(item.get("item_id")): float(item.get("score") or 0.0)
                for item in ranked_signals
                if item.get("item_type") == "memory"
            }
            outcome_weight = policy.reward_for("accepted")
            assert outcome_weight is not None
            for memory in retrieved_memories:
                memory_id = str(memory.get("id", ""))
                if not memory_id:
                    continue
                score = max(memory_scores.get(memory_id, 0.0), 0.1)
                aggregate = aggregates[memory_id]
                aggregate["adjustment"] = float(aggregate["adjustment"]) + (
                    outcome_weight * score
                )
                aggregate["accepted_count"] = int(aggregate["accepted_count"]) + 1

        tenant_key = self._tenant_key(tenant_id)
        self._conn.execute(
            "DELETE FROM cortex_memory_feedback_scores WHERE tenant_id = %s",
            (tenant_key,),
        )
        for memory_id, aggregate in aggregates.items():
            adjustment = max(min(float(aggregate["adjustment"]), 0.5), -0.5)
            self._conn.execute(
                """
                INSERT INTO cortex_memory_feedback_scores (
                    memory_id, tenant_id, confidence_adjustment,
                    accepted_count, rejected_count, ignored_count
                ) VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    memory_id,
                    tenant_key,
                    adjustment,
                    int(aggregate["accepted_count"]),
                    int(aggregate["rejected_count"]),
                    int(aggregate["ignored_count"]),
                ),
            )
        self._conn.commit()
        observe_learning_recompute(
            status="success", duration_s=time.monotonic() - start
        )
        return len(aggregates)

    @staticmethod
    def _normalize_learning_row(
        row: tuple,
    ) -> tuple[object, object, object, object, object]:
        if len(row) == 3:
            outcome, retrieved_memories_json, ranked_signals_json = row
            return (
                outcome,
                retrieved_memories_json,
                ranked_signals_json,
                None,
                None,
            )
        if len(row) == 4:
            (
                outcome,
                retrieved_memories_json,
                ranked_signals_json,
                hypothesis_payload_json,
            ) = row
            return (
                outcome,
                retrieved_memories_json,
                ranked_signals_json,
                hypothesis_payload_json,
                None,
            )
        (
            verification_payload,
            retrieved_memories_json,
            ranked_signals_json,
            hypothesis_payload_json,
            learning_policy_payload,
        ) = row
        return (
            verification_payload,
            retrieved_memories_json,
            ranked_signals_json,
            hypothesis_payload_json,
            learning_policy_payload,
        )

    @staticmethod
    def _is_attested_acceptance(payload: object) -> bool:
        if not isinstance(payload, dict):
            if isinstance(payload, str):
                return False
            raise ValueError("stored learning replay reward inputs are malformed")
        result = VerificationResult.from_payload(payload)
        return result.outcome == "accepted" and is_chips_attested(result)

    @staticmethod
    def _learning_policy(payload: object) -> LearningPolicy:
        if payload is None:
            return DEFAULT_LEARNING_POLICY
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError as error:
                raise ValueError("stored learning replay policy is malformed") from error
        if not isinstance(payload, dict):
            raise ValueError("stored learning replay policy is malformed")
        version = payload.get("version")
        weights = payload.get("outcome_weights")
        if not isinstance(version, str) or not isinstance(weights, dict):
            raise ValueError("stored learning replay policy is malformed")
        return LearningPolicy(version=version, outcome_weights=weights)

    @staticmethod
    def _load_json_list(value: object) -> list:
        if value is None:
            return []
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                return []
            return parsed if isinstance(parsed, list) else []
        return []

    @staticmethod
    def _cited_memory_ids_from_payload(hypothesis_payload_json: object) -> set[str]:
        if not hypothesis_payload_json:
            return set()
        if isinstance(hypothesis_payload_json, dict):
            hypothesis_payload = hypothesis_payload_json
        elif isinstance(hypothesis_payload_json, str):
            try:
                hypothesis_payload = json.loads(hypothesis_payload_json)
            except json.JSONDecodeError:
                return set()
        else:
            return set()
        cited_evidence = hypothesis_payload.get("cited_evidence")
        if not isinstance(cited_evidence, list):
            return set()
        memory_ids = set()
        for evidence_id in cited_evidence:
            if not isinstance(evidence_id, str) or not evidence_id.startswith("mem:"):
                continue
            memory_id = evidence_id.removeprefix("mem:")
            if memory_id:
                memory_ids.add(memory_id)
        return memory_ids

    def load_adjustments(self, tenant_id: str | None = None) -> dict[str, float]:
        tenant_key = self._tenant_key(tenant_id)
        rows = self._conn.execute(
            """
            SELECT memory_id, confidence_adjustment
            FROM cortex_memory_feedback_scores
            WHERE tenant_id = %s
            """,
            (tenant_key,),
        ).fetchall()
        return {str(memory_id): float(adjustment) for memory_id, adjustment in rows}

    def _fetch_learning_rows(self, tenant_id: str | None = None) -> list[tuple]:
        from chips.tenant import build_tenant_scope

        scoped = build_tenant_scope(
            ["e.status = 'ready'"],
            [],
            tenant_id,
            column="e.tenant_id",
        )
        conditions = [sql.SQL("e.status = 'ready'")]
        if tenant_id is not None:
            conditions.append(sql.SQL("e.tenant_id = %s"))
        query = sql.SQL(
            """
            SELECT e.reward_inputs, e.retrieved_memories, e.ranked_signals,
                   e.hypothesis_payload, e.learning_policy
            FROM cortex_learning_replay_events e
            WHERE {}
            """
        ).format(sql.SQL(" AND ").join(conditions))
        return self._conn.execute(
            query,
            tuple(scoped.params),
        ).fetchall()
