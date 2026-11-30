from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from chips.compiler.agent_brief import agent_brief_sha256
from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_live_brief_resolver import (
    compiler_build_manifest,
    make_live_mcp_persisted_brief_resolver,
)


def _build_root(tmp_path: Path) -> Path:
    source = tmp_path / "src" / "chips" / "compiler"
    source.mkdir(parents=True, exist_ok=True)
    (source / "builder.py").write_text("value = 1\n", encoding="utf-8")
    return tmp_path


def test_build_identity_covers_dirty_and_new_compiler_source(tmp_path: Path) -> None:
    root = _build_root(tmp_path)
    first, manifest = compiler_build_manifest(root)
    assert "src/chips/compiler/builder.py" in manifest
    (root / "src" / "chips" / "compiler" / "builder.py").write_text(
        "value = 2\n", encoding="utf-8"
    )
    second, _ = compiler_build_manifest(root)
    assert second != first
    (root / "src" / "chips" / "compiler" / f"new_{uuid4().hex}.py").write_text(
        "new = True\n", encoding="utf-8"
    )
    third, _ = compiler_build_manifest(root)
    assert third != second


def test_live_resolver_checks_source_build_and_exact_audited_projection(tmp_path: Path) -> None:
    root = _build_root(tmp_path)
    build_identity, _ = compiler_build_manifest(root)
    task = ForwardTask(
        task_id="live-brief",
        task_text="fix uncited replay",
        base_revision="a" * 40,
        acceptance_contract_artifact_id="contract:live-brief",
        task_kind="bugfix",
        source_refs=("contract:live-brief",),
        source_paths=("src/chips/compiler/learning.py",),
    )
    brief_id = uuid4()
    brief = SimpleNamespace(
        brief_id=brief_id,
        task=task.task_text,
        file_selection=SimpleNamespace(items=[SimpleNamespace(
            path=task.source_paths[0], source_commit_ids=(task.base_revision,),
        )]),
    )
    repository = Mock()
    repository.get_for_tenant.return_value = brief
    projection = {"source": "exact"}
    expected_hash = agent_brief_sha256(projection)
    resolver = make_live_mcp_persisted_brief_resolver(
        repository,
        tenant_id=None,
        source_root=root,
        compiler_root=root,
        expected_agent_brief_sha256=expected_hash,
        expected_compiler_build_identity=build_identity,
    )
    with patch(
        "chips.evaluation.forward_live_brief_resolver.source_proof_issues", return_value=[]
    ), patch(
        "chips.evaluation.forward_live_brief_resolver.context_brief_to_agent_projection",
        return_value=projection,
    ) as project:
        resolved = resolver(task, f"brief:{brief_id}")
        assert resolved is not None
        assert resolved.compiler_revision is None
        assert resolved.compiler_build_identity == build_identity
        project.return_value = {"source": "changed"}
        assert resolver(task, f"brief:{brief_id}") is None
        project.return_value = projection
        (root / "src" / "chips" / "compiler" / "builder.py").write_text(
            "value = 2\n", encoding="utf-8"
        )
        assert resolver(task, f"brief:{brief_id}") is None
