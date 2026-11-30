"""A2: only code-shaped task terms may anchor symbols; plain words never do."""
from __future__ import annotations

from types import SimpleNamespace

from chips.compiler.agent_brief import _selected_evidence
from chips.compiler.task_anchors import code_shaped_identifiers


def test_snake_pascal_and_camel_case_terms_are_kept_in_task_order():
    task = "fix the login crash in run_pipeline via UserStore.getById"

    assert code_shaped_identifiers(task) == ("run_pipeline", "UserStore", "getById")


def test_plain_words_never_anchor():
    assert code_shaped_identifiers("run main test get the login crash") == ()


def _item(evidence_id: str, weight: float) -> SimpleNamespace:
    return SimpleNamespace(evidence_id=evidence_id, kind="structural", weight=weight, refs={})


def test_selected_evidence_prefers_code_shaped_task_symbol_over_common_word_symbol():
    run_symbol = _item("struct:app.py:run", 0.9)
    resolver = _item("struct:app.py:resolve_brief", 0.1)
    brief = SimpleNamespace(
        task="run the resolve_brief fix",
        evidence_bundle=SimpleNamespace(evidence=[run_symbol, resolver]),
    )

    assert _selected_evidence(brief, 1) == [resolver]


def test_tiered_anchors_use_code_shaped_terms_when_present_else_words():
    from chips.compiler.task_anchors import tiered_anchor_names

    assert tiered_anchor_names("run the resolve_brief fix") == ["resolve_brief"]
    assert tiered_anchor_names("Fix recompute when cited") == ["Fix", "recompute", "when", "cited"]
