"""A4: proof line numbers must count only '\n', exactly as tree-sitter does."""
from __future__ import annotations

import subprocess
import uuid
from pathlib import Path

from chips.compiler.models import EvidenceItem
from chips.compiler.source_proof import _proves_exact_span

FORM_FEED = "\x0c"


def _repo(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / uuid.uuid4().hex  # conftest tmp_path is reused per test name
    root.mkdir(parents=True)
    source = f"def a():\n    return 1  # {FORM_FEED} page break\n\n\ndef b():\n    return 2\n"
    (root / "m.py").write_text(source, encoding="utf-8", newline="")
    for args in (["init", "-q"], ["add", "m.py"],
                 ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "m"]):
        subprocess.run(["git", "-C", str(root), *args], check=True)
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()
    return root, head


def test_span_after_a_form_feed_line_is_proved_by_newline_numbering(tmp_path):
    root, head = _repo(tmp_path)
    quote = "def b():\n    return 2"
    item = EvidenceItem(
        evidence_id="struct:m.py:b", kind="structural", label="b", text=quote, weight=0.0,
        refs={"evidence_refs": [{"revision": head, "path": "m.py",
                                 "start_line": 5, "end_line": 6, "quote": quote}]},
    )

    assert _proves_exact_span(item, root) is True


def test_blob_at_a_full_revision_is_fetched_once_across_proofs(tmp_path, monkeypatch):
    """A3: git spawns per brief are bounded; immutable blobs are memoized."""
    import chips.compiler.source_proof as source_proof

    root, head = _repo(tmp_path)
    calls = []
    real_run = subprocess.run

    def counting_run(cmd, *args, **kwargs):
        calls.append(cmd)
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(source_proof.subprocess, "run", counting_run)
    quote = "def b():\n    return 2"
    for index in range(3):
        item = EvidenceItem(
            evidence_id=f"struct:m.py:b{index}", kind="structural", label="b", text=quote, weight=0.0,
            refs={"evidence_refs": [{"revision": head, "path": "m.py",
                                     "start_line": 5, "end_line": 6, "quote": quote}]},
        )
        assert _proves_exact_span(item, root) is True

    assert sum(1 for cmd in calls if "show" in cmd) == 1


def test_crlf_blob_lines_prove_lf_quotes(tmp_path):
    """A blob committed with CRLF endings must still prove its lines (CR is not content)."""
    root = tmp_path / uuid.uuid4().hex
    root.mkdir(parents=True)
    (root / "m.py").write_bytes(b"def a():\r\n    return 1\r\n")
    for args in (["init", "-q"], ["config", "core.autocrlf", "false"], ["add", "m.py"],
                 ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "m"]):
        subprocess.run(["git", "-C", str(root), *args], check=True)
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()
    quote = "def a():\n    return 1"
    item = EvidenceItem(
        evidence_id="struct:m.py:a", kind="structural", label="a", text=quote, weight=0.0,
        refs={"evidence_refs": [{"revision": head, "path": "m.py",
                                 "start_line": 1, "end_line": 2, "quote": quote}]},
    )

    assert _proves_exact_span(item, root) is True
