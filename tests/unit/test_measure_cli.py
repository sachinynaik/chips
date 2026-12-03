"""CLI: hook checkpoint files are read from a directory, filled, and written as counts."""
from __future__ import annotations

import json
import uuid

from chips.measure.__main__ import main
from tests.unit.test_measure_claude import _transcript


def test_checkpoint_directory_is_filled_into_the_snapshot(tmp_path, capsys):
    base = tmp_path / uuid.uuid4().hex  # conftest tmp_path is reused per test name
    home = base / "home"
    transcript = _transcript(home / ".claude")  # -> home/.claude/projects/C--repo/abc-session.jsonl
    assert transcript.exists()
    checkpoints = base / "checkpoints"
    checkpoints.mkdir(parents=True)
    hook_row = {
        "kind": "checkpoint", "agent": "claude", "session_id": "abc-session", "repo": "x",
        "ts": "2026-11-30T10:04:30+00:00", "context_tokens": None, "requests_since_clear": None,
        "deferral_asked": False, "brief_served": True,
    }
    (checkpoints / "abc-session.jsonl").write_text(json.dumps(hook_row) + "\n", encoding="utf-8")
    late = {**hook_row, "session_id": "zzz-unseen"}
    (checkpoints / "zzz-unseen.jsonl").write_text(json.dumps(late) + "\n", encoding="utf-8")

    out = base / "out"
    assert main(["--out", str(out), "--home", str(home), "--since", "2026-01-01T00:00:00+00:00",
                 "--checkpoints", str(checkpoints)]) == 0

    run_dir = next(out.iterdir())
    rows = [json.loads(line) for line in (run_dir / "checkpoints.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["session_id"] for r in rows] == ["abc-session", "zzz-unseen"]
    assert (rows[0]["context_tokens"], rows[0]["requests_since_clear"], rows[0]["requests_after_checkpoint"]) == (
        1010, 2, 0,
    )
    gaps = [json.loads(line) for line in (run_dir / "checkpoint_gaps.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [g["scope_id"] for g in gaps] == ["zzz-unseen@2026-11-30T10:04:30+00:00"]


def test_invalid_and_temp_checkpoint_files_never_leak_content(tmp_path):
    from chips.measure.__main__ import read_checkpoint_dir

    directory = tmp_path / uuid.uuid4().hex
    directory.mkdir(parents=True)
    (directory / "s1.jsonl").write_text('{"kind": "checkpoint", "prompt": "SECRET_TEXT"}\nnot json\n', encoding="utf-8")
    (directory / "s2.jsonl.tmp").write_text('{"kind": "checkpoint"}\n', encoding="utf-8")

    rows, gaps = read_checkpoint_dir(directory)

    assert rows == []
    assert [g["scope_id"] for g in gaps] == ["s1:1", "s1:2"]
    assert "SECRET_TEXT" not in json.dumps(gaps)


def test_cli_links_clear_successors_and_writes_join_gaps(tmp_path, capsys):
    from tests.unit.test_measure_claude import _post_clear

    base = tmp_path / uuid.uuid4().hex
    home = base / "home"
    _transcript(home / ".claude")  # abc-session, ends with a plain "end" segment
    _post_clear(home / ".claude", "child", "abc-session")
    _post_clear(home / ".claude", "orphan", None)

    out = base / "out"
    assert main(["--out", str(out), "--home", str(home), "--since", "2026-01-01T00:00:00+00:00"]) == 0

    run_dir = next(out.iterdir())
    sessions = {r["session_id"]: r for r in map(json.loads, (run_dir / "claude_sessions.jsonl").read_text(encoding="utf-8").splitlines())}
    assert sessions["child"]["join"] == "derived"
    assert sessions["abc-session"]["clears"] == 2  # its own inline clear + the one that created "child"
    segments = [json.loads(l) for l in (run_dir / "claude_segments.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [s["boundary"] for s in segments if s["session_id"] == "abc-session"][-1] == "clear"
    gaps = [json.loads(l) for l in (run_dir / "claude_join_gaps.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(g["scope_id"], g["missing"]) for g in gaps] == [("orphan", "derived_from")]
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["claude_join_gaps"] == 1
