"""The measurement writer admits only whitelisted count rows and refuses secrets."""
from __future__ import annotations

import json
import uuid

import pytest

from chips.measure.writer import MeasurementRefused, write_rows

@pytest.fixture
def out(tmp_path):
    """conftest tmp_path is reused per test name, so isolate each run."""
    return tmp_path / uuid.uuid4().hex


SESSION = {
    "kind": "claude_session", "session_id": "abc", "repo": "spacemate_staec",
    "requests": 3, "cache_read_tokens": 10,
}


def test_valid_rows_are_written_as_jsonl(out):
    path = write_rows(out, "claude_sessions", [SESSION])

    assert [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] == [SESSION]


def test_unknown_field_refuses_the_whole_write(out):
    with pytest.raises(MeasurementRefused, match="prompt"):
        write_rows(out, "claude_sessions", [SESSION, {**SESSION, "prompt": "hello"}])

    assert not out.exists()


@pytest.mark.parametrize("secret", [
    "sk-ant-api03-" + "A" * 40,
    "ghp_" + "b" * 36,
    "AKIA" + "C" * 16,
    "-----BEGIN " + "PRIVATE KEY-----",  # split so the repo's key guard never matches the fixture
    "eyJhbGciOiJIUzI1NiJ9." + "d" * 30,
])
def test_secret_shaped_value_refuses_the_whole_write(out, secret):
    with pytest.raises(MeasurementRefused, match="secret"):
        write_rows(out, "claude_sessions", [{**SESSION, "repo": secret}])

    assert not out.exists()


def test_free_text_shaped_string_is_refused(out):
    with pytest.raises(MeasurementRefused, match="free text"):
        write_rows(out, "claude_sessions", [{**SESSION, "repo": "please refactor this module now"}])


def test_checkpoint_row_requires_the_session_length_fields(out):
    checkpoint = {
        "kind": "checkpoint", "agent": "claude", "session_id": "abc", "repo": "spacemate_staec",
        "ts": "2026-11-30T10:00:00+00:00", "context_tokens": 120_000,
        "requests_since_clear": 14, "deferral_asked": False, "brief_served": True,
        "brief_tokens": 900,
    }
    write_rows(out, "checkpoints", [checkpoint])

    incomplete = {k: v for k, v in checkpoint.items() if k != "requests_since_clear"}
    with pytest.raises(MeasurementRefused, match="requests_since_clear"):
        write_rows(out, "checkpoints", [incomplete])
