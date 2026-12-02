"""Shadow-only deterministic durability verifier.

Labels previously unlabelled decision-log rows from durable brief file history:
an adverse event within the configured window is ``bad``, an event-free mature
window is ``good``, and incomplete evidence remains ``unknown``. The result is
replayable and idempotent, but is intentionally not a Program 2
``VerificationResult`` and must not feed reward or enforcement decisions.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable

import psycopg
from psycopg import sql

from chips.compiler.decision_log_repository import (
    _SELECT_COLS,
    DecisionLogRepository,
)
from chips.compiler.models import DecisionLogEntry
from chips.tenant import build_tenant_scope
from chips.verifier.adverse_events import adverse_events_for_files
from chips.verifier.durability import DEFAULT_WINDOW_DAYS, durability_label

class Verifier:
    def __init__(
        self,
        conn: psycopg.Connection,
        *,
        window_days: int = DEFAULT_WINDOW_DAYS,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._conn = conn
        self._repo = DecisionLogRepository(conn)
        self._window_days = window_days
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))

    def run_once(self, tenant_id: str | None = None) -> int:
        """Label every decision-log row with a NULL verifier_outcome.

        Tenant-scoped, deterministic order. Returns the count newly labeled.
        """
        count = 0
        for entry in self._unlabeled(tenant_id=tenant_id):
            outcome = self._label(entry)
            if self._is_provisional(entry, outcome):
                # V2: leave verifier_outcome NULL so a later run relabels it.
                continue
            if self._repo.set_verifier_outcome(
                entry.id, outcome, tenant_id=tenant_id
            ):
                count += 1
        return count

    def _unlabeled(self, tenant_id: str | None = None) -> list[DecisionLogEntry]:
        scoped = build_tenant_scope(["verifier_outcome IS NULL"], [], tenant_id)
        conditions = [sql.SQL("verifier_outcome IS NULL")]
        if tenant_id is not None:
            conditions.append(sql.SQL("tenant_id = %s"))
        query = sql.SQL(
            "SELECT {} FROM cortex_decision_log WHERE {} "
            "ORDER BY created_at ASC, id ASC"
        ).format(sql.SQL(_SELECT_COLS), sql.SQL(" AND ").join(conditions))
        rows = self._conn.execute(
            query,
            tuple(scoped.params),
        ).fetchall()
        return [DecisionLogRepository._row_to_entry(r) for r in rows]

    def _is_provisional(self, entry: DecisionLogEntry, outcome: dict) -> bool:
        """An unknown label that time can still resolve must not be persisted.

        ``set_verifier_outcome`` writes only once (NULL rows), so persisting
        ``window_not_matured`` — or ``no_outcome_files`` while edited files may
        still be recorded inside the window — would freeze the row at unknown.
        """
        reason = outcome.get("reason")
        if outcome.get("status") != "unknown":
            return False
        if reason == "window_not_matured":
            return True
        if reason != "no_outcome_files":
            return False
        brief = self._brief_context(entry)
        if brief is None or brief[0] is None:
            return False
        return self._now_fn() < brief[0] + timedelta(days=self._window_days)

    def _label(self, entry: DecisionLogEntry) -> dict:
        """STEP 2: durability shadow rule over stored brief outcome files.

        If the brief has edited files recorded, label via the deterministic
        durability rule. If the brief row is missing, keep the Foundation-safe
        unknown label rather than minting a false good/bad outcome.
        """
        brief = self._brief_context(entry)
        if brief is None:
            return {"status": "unknown", "reason": "brief_not_found"}

        brief_time, edited_files = brief
        if brief_time is None:
            return {"status": "unknown", "reason": "invalid_brief_timestamp"}
        if edited_files is None:
            return {"status": "unknown", "reason": "invalid_outcome_files"}
        if not edited_files:
            return {"status": "unknown", "reason": "no_outcome_files"}

        adverse_events = adverse_events_for_files(
            self._conn,
            edited_files,
            after=brief_time,
            before=brief_time + timedelta(days=self._window_days),
            tenant_id=entry.tenant_id,
        )
        return durability_label(
            edited_files=edited_files,
            brief_time=brief_time,
            adverse_events=adverse_events,
            now=self._now_fn(),
            window_days=self._window_days,
        )

    def _brief_context(
        self, entry: DecisionLogEntry
    ) -> tuple[datetime | None, list[str] | None] | None:
        row = self._conn.execute(  # type: ignore[arg-type]
            # V11: label only from the decision's own tenant's brief. cortex_briefs.tenant_id
            # is uuid but decision tenants are text, so compare as text (never cast the input).
            "SELECT generated_at, agent_edited_files FROM cortex_briefs "
            "WHERE brief_id = %s AND tenant_id::text IS NOT DISTINCT FROM %s",
            (str(entry.brief_id), entry.tenant_id),
        ).fetchone()
        if row is None:
            return None
        raw_generated_at = row[0]
        if (
            not isinstance(raw_generated_at, datetime)
            or raw_generated_at.tzinfo is None
            or raw_generated_at.utcoffset() is None
        ):
            return None, []
        raw_edited_files = row[1]
        if raw_edited_files is None:
            return raw_generated_at, []
        if not isinstance(raw_edited_files, list) or any(
            not isinstance(file_path, str) or not file_path
            for file_path in raw_edited_files
        ):
            return raw_generated_at, None
        return raw_generated_at, list(raw_edited_files)
