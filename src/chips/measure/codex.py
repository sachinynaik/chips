"""Measure Codex threads from its local sqlite stores (read-only, counts only).

Rollout files are gone, so per-request token usage is not recoverable: Codex
keeps only a per-thread ``tokens_used`` total in ``state_5.sqlite``. Turn and
item counts come from ``thread_history_1.sqlite``. What cannot be measured is
written as an explicit gap row, never as a zero.
"""
from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from chips.measure.repo import cwd_leaf, resolve_repo


def _connect_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _gap(scope_id: str, missing: str, reason: str) -> dict[str, Any]:
    return {"kind": "gap", "source": "codex", "scope_id": scope_id,
            "missing": missing, "reason": reason}


def scan_codex(
    state_db: Path, history_db: Path, *, since_epoch: int,
    resolve: Callable[[str | None], tuple[str | None, str]] = resolve_repo,
) -> list[dict[str, Any]]:
    if not state_db.exists():
        return [_gap("all", "thread_state", "state_5.sqlite is absent")]
    con = _connect_ro(state_db)
    try:
        threads = con.execute(
            "select id, cwd, model, created_at, updated_at, tokens_used "
            "from threads where updated_at > ? order by id",
            (since_epoch,),
        ).fetchall()
    finally:
        con.close()
    ids = [row[0] for row in threads]

    turns: dict[str, int] = defaultdict(int)
    durations: dict[str, int] = defaultdict(int)
    items: dict[str, Counter] = defaultdict(Counter)
    rows: list[dict[str, Any]] = []
    history_available = history_db.exists()
    if history_available and ids:
        con = _connect_ro(history_db)
        try:
            marks = ",".join("?" * len(ids))
            for thread_id, count, total in con.execute(
                f"select thread_id, count(*), coalesce(sum(duration_ms), 0) from thread_turns "
                f"where thread_id in ({marks}) group by thread_id", ids,
            ):
                turns[thread_id] = int(count)
                durations[thread_id] = int(total)
            for thread_id, item_type, count in con.execute(
                f"select thread_id, item_type, count(*) from thread_items "
                f"where thread_id in ({marks}) group by thread_id, item_type", ids,
            ):
                items[thread_id][item_type or "unknown"] = int(count)
        finally:
            con.close()
    elif not history_available:
        rows.append(_gap("all", "thread_history", "thread_history_1.sqlite is absent"))

    for thread_id, cwd, model, created, updated, tokens_used in threads:
        by_type = items.get(thread_id, Counter())
        repo, resolved_by = resolve(cwd or None)
        rows.append({
            "kind": "codex_thread",
            "agent": "codex",
            "thread_id": thread_id,
            "repo": repo,
            "repo_resolved_by": resolved_by,
            "cwd_leaf": cwd_leaf(cwd),
            "model": model,
            "created_epoch": created,
            "updated_epoch": updated,
            "tokens_used_total": int(tokens_used or 0),
            "turns": turns.get(thread_id, 0) if history_available else None,
            "turn_duration_ms_total": durations.get(thread_id, 0) if history_available else None,
            "user_messages": by_type.get("userMessage", 0) if history_available else None,
            "compactions": by_type.get("contextCompaction", 0) if history_available else None,
            "items_by_type": dict(sorted(by_type.items())) if history_available else None,
        })
        rows.append(_gap(
            thread_id, "per_request_tokens",
            "Codex stores only a per-thread token total; rollout files are deleted",
        ))
    return rows
