from __future__ import annotations

from chips.compiler.builder import _retrieved_items_from_retrieval


def test_projection_uses_only_actual_non_empty_file_signal_paths() -> None:
    retrieved = _retrieved_items_from_retrieval(
        memories=[],
        diffs=[],
        file_signals=[
            {"file_path": "src/first.py"},
            {"file_path": ""},
            {"file_path": None},
            {"file_path": 42},
            {},
            {"file_path": "src/second.py"},
            {"file_path": "src/first.py"},
        ],
        structural_items=[],
    )

    assert retrieved.files == ["src/first.py", "src/second.py"]
    assert retrieved.symbols == []


def test_projection_includes_unique_structural_item_ids_in_source_order() -> None:
    retrieved = _retrieved_items_from_retrieval(
        memories=[],
        diffs=[],
        file_signals=[],
        structural_items=[
            {"item_id": "struct:src/a.py#one"},
            {"item_id": "struct:src/b.py#two"},
            {"item_id": "struct:src/a.py#one"},
        ],
    )

    assert retrieved.symbols == ["struct:src/a.py#one", "struct:src/b.py#two"]


def test_projection_ignores_missing_empty_and_non_string_structural_ids() -> None:
    retrieved = _retrieved_items_from_retrieval(
        memories=[],
        diffs=[],
        file_signals=[],
        structural_items=[
            {},
            {"item_id": ""},
            {"item_id": None},
            {"item_id": 42},
            {"item_id": "struct:src/valid.py#symbol"},
        ],
    )

    assert retrieved.symbols == ["struct:src/valid.py#symbol"]


def test_projection_with_empty_inputs_does_not_invent_retrieved_layers() -> None:
    retrieved = _retrieved_items_from_retrieval(
        memories=[], diffs=[], file_signals=[], structural_items=[]
    )

    assert retrieved.memories == []
    assert retrieved.files == []
    assert retrieved.symbols == []
    assert retrieved.traces == []
    assert retrieved.tests == []
    assert retrieved.diffs == []


def test_projection_preserves_deterministically_retrieved_test_paths() -> None:
    retrieved = _retrieved_items_from_retrieval(
        memories=[],
        diffs=[],
        file_signals=[],
        structural_items=[],
        related_tests=["tests/test_auth.py", "tests/test_auth.py", "", 42],
    )

    assert retrieved.tests == ["tests/test_auth.py"]
