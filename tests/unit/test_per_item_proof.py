"""3f / owner ruling D1: serve the provable parts of a brief and list what was dropped."""
from __future__ import annotations

import subprocess
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from chips.compiler.file_selection import FileSelection, FileSelectionOrigin, SelectedFile
from chips.compiler.models import ContextBrief, EvidenceBundle, EvidenceItem, RetrievedItems
from chips.compiler.brief_proof import prove_agent_brief


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def _repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / f"repo-{uuid4().hex}"  # conftest tmp_path is reused per test name
    repo.mkdir(parents=True)
    _git(repo, "init", "-q")
    (repo / "sample.py").write_text("answer = 42\nother = 1\n", encoding="utf-8")
    _git(repo, "add", "sample.py")
    _git(repo, "-c", "user.name=T", "-c", "user.email=t@t", "commit", "-qm", "s")
    return repo, _git(repo, "rev-parse", "HEAD")


def _item(evidence_id: str, revision: str, quote: str, line: int = 1) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=evidence_id, kind="memory", label=evidence_id, text=quote,
        refs={"evidence_refs": [{"revision": revision, "path": "sample.py",
                                 "start_line": line, "end_line": line, "quote": quote}]},
    )


def _brief(revision: str, evidence: list[EvidenceItem], **changes) -> ContextBrief:
    brief_id = uuid4()
    brief = ContextBrief(
        brief_id=brief_id, task="Inspect sample", scope=None,
        generated_at=datetime.now(timezone.utc), latency_ms=1, task_kind="implementation",
        retrieved=RetrievedItems(files=["sample.py"]), ranked_signals=[], hard_constraints=[],
        compressed_context="",
        file_selection=FileSelection(
            origin=FileSelectionOrigin.EXPLICIT, repository_id=None, candidate_limit=None,
            items=(SelectedFile("sample.py", (revision,)),),
        ),
        evidence_bundle=EvidenceBundle(bundle_id=brief_id, evidence=evidence),
    )
    return replace(brief, **changes)


def test_fully_proven_brief_is_verified_with_nothing_dropped(tmp_path):
    repo, rev = _repo(tmp_path)

    proof = prove_agent_brief(_brief(rev, [_item("mem:a", rev, "answer = 42")]), repo)

    assert proof.status == "verified"
    assert proof.dropped == []
    assert [e["evidence_id"] for e in proof.projection["evidence"]] == ["mem:a"]


def test_unproven_item_is_dropped_and_the_rest_is_served(tmp_path):
    repo, rev = _repo(tmp_path)
    brief = _brief(rev, [_item("mem:good", rev, "answer = 42"), _item("mem:bad", rev, "answer = 43")])

    proof = prove_agent_brief(brief, repo)

    assert proof.status == "partial"
    assert [e["evidence_id"] for e in proof.projection["evidence"]] == ["mem:good"]
    assert proof.dropped == [{"id": "mem:bad", "reason": "no_exact_source_span"}]


def test_unproven_policy_claim_is_dropped_not_served(tmp_path):
    repo, rev = _repo(tmp_path)
    brief = _brief(rev, [_item("mem:a", rev, "answer = 42")], hard_constraints=["MUST NOT touch x"])

    proof = prove_agent_brief(brief, repo)

    assert proof.status == "partial"
    assert proof.projection["constraints"] == []
    assert {"id": "policy:0", "reason": "unverified_constraint"} in proof.dropped


def test_dirty_selected_file_is_dropped_but_proven_evidence_is_served(tmp_path):
    repo, rev = _repo(tmp_path)
    (repo / "sample.py").write_text("answer = 42\nother = 2\n", encoding="utf-8")

    proof = prove_agent_brief(_brief(rev, [_item("mem:a", rev, "answer = 42")]), repo)

    assert proof.status == "partial"
    assert proof.projection["file_selection"]["items"] == []
    assert proof.projection["files"] == []
    assert {"id": "file:sample.py", "reason": "file_not_clean"} in proof.dropped
    assert [e["evidence_id"] for e in proof.projection["evidence"]] == ["mem:a"]


def test_nothing_provable_is_unavailable(tmp_path):
    repo, rev = _repo(tmp_path)
    brief = _brief(rev, [_item("mem:bad", rev, "nope")], file_selection=FileSelection(
        origin=FileSelectionOrigin.EXPLICIT, repository_id=None, candidate_limit=None, items=(),
    ), retrieved=RetrievedItems())

    proof = prove_agent_brief(brief, repo)

    assert proof.status == "unavailable"
    assert proof.projection is None
    assert {"id": "mem:bad", "reason": "no_exact_source_span"} in proof.dropped


def test_brief_emptied_by_the_compact_check_is_unavailable_not_partial(tmp_path, monkeypatch):
    # S2-2: the emptiness check ran before compact pruning, so a brief whose every
    # item failed only the compact check was served as "partial" with nothing in it.
    repo, rev = _repo(tmp_path)
    brief = _brief(rev, [_item("mem:a", rev, "answer = 42")], file_selection=FileSelection(
        origin=FileSelectionOrigin.EXPLICIT, repository_id=None, candidate_limit=None, items=(),
    ), retrieved=RetrievedItems())
    monkeypatch.setattr("chips.compiler.brief_proof._compact_item_proved", lambda item, root: False)

    proof = prove_agent_brief(brief, repo)

    assert proof.status == "unavailable"
    assert proof.projection is None
    assert {"id": "mem:a", "reason": "no_exact_source_span"} in proof.dropped


def test_unconfigured_repository_is_unavailable(tmp_path):
    _, rev = _repo(tmp_path)

    proof = prove_agent_brief(_brief(rev, [_item("mem:a", rev, "answer = 42")]), None)

    assert proof.status == "unavailable"
    assert proof.issues == ["source repository root is not configured"]
