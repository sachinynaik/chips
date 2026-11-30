from __future__ import annotations

import subprocess
import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

from chips.compiler.file_selection import FileSelection, FileSelectionOrigin, SelectedFile
from chips.compiler.evidence_bundle import assemble_evidence_bundle
from chips.compiler.builder import BriefBuilder
from chips.compiler.models import Constraint, ContextBrief, EvidenceBundle, EvidenceItem, RetrievedItems, SoftContextItem
from chips.compiler.source_proof import (
    agent_projection_source_proof_issues,
    current_clean_revision,
    source_proof_issues,
)
from chips.compiler.structural import retrieve_structural


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
    ).stdout.strip()


def _brief(revision: str, quote: str) -> ContextBrief:
    brief_id = uuid4()
    evidence = EvidenceItem(
        evidence_id="mem:source-fact", kind="memory", label="source fact", text=quote,
        refs={"evidence_refs": [{
            "revision": revision, "path": "sample.py", "start_line": 1,
            "end_line": 1, "quote": quote,
        }]},
    )
    return ContextBrief(
        brief_id=brief_id, task="Inspect sample", scope=None,
        generated_at=datetime.now(timezone.utc), latency_ms=1,
        task_kind="implementation", retrieved=RetrievedItems(files=["sample.py"]),
        ranked_signals=[], hard_constraints=[], compressed_context="",
        file_selection=FileSelection(
            origin=FileSelectionOrigin.EXPLICIT, repository_id=None, candidate_limit=None,
            items=(SelectedFile("sample.py", (revision,)),),
        ),
        evidence_bundle=EvidenceBundle(bundle_id=brief_id, evidence=[evidence]),
    )


def test_exact_git_span_proves_agent_claim(tmp_path, monkeypatch):
    from chips.mcp.modules.brief import verified_agent_brief_to_wire

    repo = tmp_path / f"repo-{uuid4().hex}"
    repo.mkdir()
    _git(repo, "init")
    (repo / "sample.py").write_text("answer = 42\n", encoding="utf-8")
    _git(repo, "add", "-f", "sample.py")
    _git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "source")
    revision = _git(repo, "rev-parse", "HEAD")
    assert current_clean_revision(repo, ["sample.py"]) == revision
    assert source_proof_issues(_brief(revision, "answer = 42"), repo) == []
    monkeypatch.setenv("CHIPS_REPO_ROOT", str(repo))
    payload, issues = verified_agent_brief_to_wire(_brief(revision, "answer = 42"))
    assert issues == []
    assert payload is not None
    assert payload["evidence"][0]["text"] == "answer = 42"
    assert agent_projection_source_proof_issues(payload, repo) == []
    compact_span = payload["evidence"][0]["refs"]["evidence_refs"][0]
    assert compact_span["kind"] == "git_span"
    assert "quote" not in compact_span
    payload["evidence"][0]["text"] = "answer = 43"
    assert agent_projection_source_proof_issues(payload, repo)
    with (
        patch("chips.mcp.server._get_conn", return_value=MagicMock()),
        patch("chips.mcp.server._get_embedder", return_value=MagicMock()),
        patch("chips.mcp.server.BriefBuilder") as builder_cls,
    ):
        builder_cls.return_value.build_and_log.return_value = _brief(revision, "answer = 42")
        from chips.mcp.server import get_context_brief
        response = get_context_brief(task="Inspect sample")
    assert response["status"] == "verified"
    assert response["agent_brief"]["evidence"][0]["text"] == "answer = 42"
    assert len(response["agent_brief_sha256"]) == 64
    assert "compressed_context" not in response
    (repo / "sample.py").write_text("answer = 43\n", encoding="utf-8")
    assert current_clean_revision(repo, ["sample.py"]) is None
    assert any("not all clean" in issue for issue in source_proof_issues(
        _brief(revision, "answer = 42"), repo,
    ))


def test_missing_or_inexact_source_cannot_prove_claim(tmp_path):
    repo = tmp_path / f"repo-{uuid4().hex}"
    repo.mkdir()
    _git(repo, "init")
    (repo / "sample.py").write_text("answer = 42\n", encoding="utf-8")
    _git(repo, "add", "-f", "sample.py")
    _git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "source")
    revision = _git(repo, "rev-parse", "HEAD")
    brief = _brief(revision, "answer = 43")
    assert any("evidence has no exact" in issue for issue in source_proof_issues(brief, repo))
    brief.evidence_bundle = EvidenceBundle(
        bundle_id=brief.brief_id,
        evidence=[EvidenceItem(
            evidence_id="mem:source-less", kind="memory", label="unsupported",
            text="unproved summary", refs={},
        )],
    )
    assert any("mem:source-less" in issue for issue in source_proof_issues(brief, repo))
    brief.file_selection = FileSelection(
        origin=FileSelectionOrigin.EXPLICIT, repository_id=None, candidate_limit=None,
        items=(SelectedFile("sample.py", ()),),
    )
    assert any("selected file has no revision" in issue for issue in source_proof_issues(brief, repo))


def test_unproved_policy_claim_is_rejected(tmp_path):
    repo = tmp_path / f"repo-{uuid4().hex}"
    repo.mkdir()
    _git(repo, "init")
    brief = _brief("a" * 40, "answer = 42")
    brief.hard_constraints = ["Do not change sample.py"]
    assert any("policy claim 0 has no source-span" in issue for issue in source_proof_issues(brief, repo))


def test_empty_brief_is_not_mislabeled_verified(tmp_path):
    repo = tmp_path / f"repo-{uuid4().hex}"
    repo.mkdir()
    _git(repo, "init")
    brief = _brief("a" * 40, "answer = 42")
    brief.file_selection = FileSelection(FileSelectionOrigin.NONE, None, None, ())
    brief.evidence_bundle = EvidenceBundle(bundle_id=brief.brief_id)
    brief.retrieved.files = []
    assert "brief contains no source-backed evidence" in source_proof_issues(brief, repo)


def test_git_span_constraint_is_proved(tmp_path):
    repo = tmp_path / f"repo-{uuid4().hex}"
    repo.mkdir()
    _git(repo, "init")
    (repo / "sample.py").write_text("never bypass auth\n", encoding="utf-8")
    _git(repo, "add", "-f", "sample.py")
    _git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "source")
    revision = _git(repo, "rev-parse", "HEAD")
    brief = _brief(revision, "never bypass auth")
    constraint = Constraint(
        id=uuid4(), tenant_id=None, scope_pattern="*", kind="forbidden",
        text="never bypass auth", source_kind="git_span",
        source_ref=json.dumps({
            "revision": revision, "path": "sample.py", "start_line": 1, "end_line": 1,
        }),
    )
    bundle = assemble_evidence_bundle(brief.brief_id, [constraint], [])
    brief.evidence_bundle = bundle
    brief.hard_constraints = ["MUST NOT: never bypass auth"]
    assert source_proof_issues(brief, repo) == []
    from chips.compiler.agent_brief import context_brief_to_agent_projection
    projection = context_brief_to_agent_projection(brief)
    assert projection["constraint_evidence"][0]["refs"]["evidence_refs"][0]["revision"] == revision


def test_ast_symbol_can_be_proved_from_current_git_blob(tmp_path):
    repo = tmp_path / f"repo-{uuid4().hex}"
    repo.mkdir()
    _git(repo, "init")
    (repo / "sample.py").write_text("def answer():\n    return 42\n", encoding="utf-8")
    _git(repo, "add", "-f", "sample.py")
    _git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "source")
    revision = _git(repo, "rev-parse", "HEAD")
    symbols = retrieve_structural(["sample.py"], base_path=repo)
    assert symbols
    symbol = symbols[0]
    quote = symbol["source_quote"]
    ref = {
        "revision": revision, "path": "sample.py",
        "start_line": symbol["start_line"], "end_line": symbol["end_line"],
        "quote": quote,
    }
    brief = _brief(revision, quote)
    brief.retrieved.symbols = [symbol["item_id"]]
    brief.evidence_bundle = assemble_evidence_bundle(
        brief.brief_id, [], [SoftContextItem(
            item_id=symbol["item_id"], category="structural", text=quote,
            refs={"evidence_refs": [ref]},
        )],
    )
    assert source_proof_issues(brief, repo) == []


def test_builder_emits_verified_structural_evidence_from_clean_source(tmp_path):
    repo = tmp_path / f"repo-{uuid4().hex}"
    repo.mkdir()
    _git(repo, "init")
    (repo / "sample.py").write_text("def answer():\n    return 42\n", encoding="utf-8")
    _git(repo, "add", "-f", "sample.py")
    _git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "source")
    revision = _git(repo, "rev-parse", "HEAD")
    compressor = MagicMock(compress_with_trace=MagicMock(return_value=("", {})))
    builder = BriefBuilder(
        conn=MagicMock(),
        embedder=MagicMock(embed=MagicMock(return_value=[0.1] * 768)),
        compressor=compressor,
    )
    with (
        patch("chips.compiler.builder.retrieve_memories", return_value=[]),
        patch("chips.compiler.builder.retrieve_file_signals", return_value=[]),
        patch("chips.compiler.builder.retrieve_related_tests", return_value=[]),
        patch("chips.compiler.builder.retrieve_diffs", return_value=[]),
        patch("chips.compiler.builder.ConstraintRepository.for_scope", return_value=[]),
        patch("chips.compiler.builder.BriefLearningService.load_adjustments", return_value={}),
        patch.object(BriefBuilder, "_persist"),
    ):
        brief = builder.build(
            "Inspect answer", files=["sample.py"], repo_root=repo,
            allow_live_probes=False, include_compressed_context=False,
        )
    assert brief.file_selection.items[0].source_commit_ids == (revision,)
    assert brief.retrieved.symbols
    compressor.compress_with_trace.assert_not_called()
    assert source_proof_issues(brief, repo) == []
