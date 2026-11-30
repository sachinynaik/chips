"""Codex measurement from the local sqlite stores: counts only, token gaps explicit."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from chips.measure.codex import scan_codex

SINCE_EPOCH = 1_700_000_000


def _stores(tmp_path: Path) -> tuple[Path, Path]:
    state = tmp_path / "state_5.sqlite"
    history = tmp_path / "thread_history_1.sqlite"
    for stale in (state, history):  # conftest tmp_path is reused per test name
        stale.unlink(missing_ok=True)
    con = sqlite3.connect(state)
    con.execute("create table threads (id text primary key, cwd text, model text, created_at int, "
                "updated_at int, tokens_used int, title text)")
    con.executemany("insert into threads values (?,?,?,?,?,?,?)", [
        ("t1", "\\\\?\\C:\\sachinynaik\\spacemate_chat_system", "gpt-5", 1_800_000_000,
         1_800_000_500, 123_456, "PLANTED_TITLE"),
        ("t2", "C:\\sachinynaik\\other", "gpt-5", 1_800_000_000, 1_800_000_100, 10, "x"),
        ("old", "C:\\x", "gpt-5", 1, 2, 99, "x"),
    ])
    con.commit()
    con.close()
    con = sqlite3.connect(history)
    con.execute("create table thread_turns (thread_id text, turn_id text, duration_ms int)")
    con.execute("create table thread_items (thread_id text, turn_id text, item_id text, "
                "item_type text, item_json text)")
    con.executemany("insert into thread_turns values (?,?,?)", [("t1", "a", 1000), ("t1", "b", 2500)])
    con.executemany("insert into thread_items values (?,?,?,?,?)", [
        ("t1", "a", "i1", "userMessage", json.dumps({"text": "PLANTED_CODEX_PROMPT"})),
        ("t1", "a", "i2", "commandExecution", "{}"),
        ("t1", "b", "i3", "contextCompaction", "{}"),
        ("t1", "b", "i4", "commandExecution", "{}"),
    ])
    con.commit()
    con.close()
    return state, history


def test_thread_rows_count_turns_items_and_compactions(tmp_path):
    state, history = _stores(tmp_path)

    rows = scan_codex(state, history, since_epoch=SINCE_EPOCH, resolve=lambda cwd: ("spacemate_chat_system", "git"))
    threads = {r["thread_id"]: r for r in rows if r["kind"] == "codex_thread"}

    assert set(threads) == {"t1", "t2"}
    t1 = threads["t1"]
    assert t1["repo"] == "spacemate_chat_system"
    assert t1["tokens_used_total"] == 123_456
    assert t1["turns"] == 2
    assert t1["turn_duration_ms_total"] == 3500
    assert t1["user_messages"] == 1
    assert t1["compactions"] == 1
    assert t1["items_by_type"] == {"commandExecution": 2, "contextCompaction": 1, "userMessage": 1}


def test_per_request_tokens_are_an_explicit_gap_not_a_zero(tmp_path):
    state, history = _stores(tmp_path)

    gaps = [r for r in scan_codex(state, history, since_epoch=SINCE_EPOCH) if r["kind"] == "gap"]

    assert {(g["scope_id"], g["missing"]) for g in gaps} == {
        ("t1", "per_request_tokens"), ("t2", "per_request_tokens"),
    }
    assert all(g["source"] == "codex" and g["reason"] for g in gaps)


def test_missing_history_store_is_a_gap_and_text_never_leaks(tmp_path):
    state, _ = _stores(tmp_path)

    rows = scan_codex(state, tmp_path / "absent.sqlite", since_epoch=SINCE_EPOCH)

    assert any(r["kind"] == "gap" and r["missing"] == "thread_history" for r in rows)
    blob = json.dumps(rows)
    assert "PLANTED_TITLE" not in blob and "PLANTED_CODEX_PROMPT" not in blob


def test_codex_repo_comes_from_the_resolver(tmp_path):
    state, history = _stores(tmp_path)

    rows = scan_codex(state, history, since_epoch=SINCE_EPOCH, resolve=lambda cwd: ("mapped", "git"))
    thread = next(r for r in rows if r.get("thread_id") == "t1")

    assert (thread["repo"], thread["repo_resolved_by"]) == ("mapped", "git")
