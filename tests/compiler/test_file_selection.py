from __future__ import annotations

from uuid import UUID

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from chips.compiler.file_selection import (
    FileSelectionOrigin,
    explicit_file_selection,
    infer_file_selection,
    is_admissible_repository_path,
)


_REPOSITORY_ID = UUID("81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa")


def test_inferred_selection_preserves_retrieval_and_commit_path_order() -> None:
    selection = infer_file_selection(
        memories=[{"source": "commit-b"}, {"source": "commit-a"}],
        paths_by_source={
            "commit-a": ["src/a.py", "src/shared.py"],
            "commit-b": ["src/b.py", "src/shared.py"],
        },
        repository_id=_REPOSITORY_ID,
        limit=3,
    )

    assert selection.origin is FileSelectionOrigin.INFERRED
    assert selection.candidate_limit == 3
    assert [item.path for item in selection.items] == [
        "src/b.py",
        "src/shared.py",
        "src/a.py",
    ]
    assert selection.items[1].source_commit_ids == ("commit-b", "commit-a")


def test_inferred_selection_deduplicates_sources_and_paths() -> None:
    selection = infer_file_selection(
        memories=[{"source": "commit-a"}, {"source": "commit-a"}, {"source": "commit-b"}],
        paths_by_source={
            "commit-a": ["src/shared.py", "src/a.py"],
            "commit-b": ["src/shared.py"],
        },
        repository_id=_REPOSITORY_ID,
        limit=5,
    )

    assert [item.path for item in selection.items] == ["src/shared.py", "src/a.py"]
    assert selection.items[0].source_commit_ids == ("commit-a", "commit-b")


def test_inferred_selection_rejects_unsafe_paths_without_claiming_none() -> None:
    selection = infer_file_selection(
        memories=[{"source": "commit-a"}],
        paths_by_source={"commit-a": ["../secret", "C:/secret", "src\\unsafe.py"]},
        repository_id=_REPOSITORY_ID,
        limit=5,
    )

    assert selection.origin is FileSelectionOrigin.INFERRED
    assert selection.items == ()
    assert selection.rejected_candidate_count == 3


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("src/chips/compiler/retrieval.py", True),
        ("", False),
        ("/etc/passwd", False),
        ("../secret", False),
        ("src/../secret", False),
        ("src\\unsafe.py", False),
        ("C:/secret", False),
        # F7: PurePosixPath folds these away, so they used to pass. Admission
        # validates the literal path and never normalizes it.
        ("./src/auth.py", False),
        ("src/./auth.py", False),
        ("src//auth.py", False),
        ("src/", False),
        ("src/.hidden.py", True),
        ("src/a..b.py", True),
    ],
)
def test_repository_path_admission_is_strict(path: str, expected: bool) -> None:
    assert is_admissible_repository_path(path) is expected


def test_inferred_selection_requires_positive_limit_and_repository_identity() -> None:
    with pytest.raises(ValueError, match="limit must be at least one"):
        infer_file_selection(
            memories=[], paths_by_source={}, repository_id=_REPOSITORY_ID, limit=0
        )
    with pytest.raises(ValueError, match="repository_id is required"):
        infer_file_selection(memories=[], paths_by_source={}, repository_id=None, limit=1)


def test_explicit_selection_rejects_unsafe_paths_and_deduplicates_once() -> None:
    selection = explicit_file_selection(
        ["src/auth.py", "src/auth.py", "tests/test_auth.py"],
        repository_id=_REPOSITORY_ID,
    )

    assert selection.origin is FileSelectionOrigin.EXPLICIT
    assert [item.path for item in selection.items] == ["src/auth.py", "tests/test_auth.py"]
    assert all(item.source_commit_ids == () for item in selection.items)

    with pytest.raises(ValueError, match="invalid explicit repository path"):
        explicit_file_selection(["../secret"], repository_id=_REPOSITORY_ID)



def test_explicit_selection_preserves_declared_commit_provenance() -> None:
    selection = explicit_file_selection(
        ["src/chips/mcp/modules/feedback.py"],
        repository_id=_REPOSITORY_ID,
        source_commit_ids=("a" * 40,),
    )

    assert selection.items[0].source_commit_ids == ("a" * 40,)

    with pytest.raises(ValueError, match="source_commit_ids"):
        explicit_file_selection(
            ["src/chips/mcp/modules/feedback.py"],
            repository_id=_REPOSITORY_ID,
            source_commit_ids=("",),
        )


_PATH_SEGMENT = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-",
    min_size=1,
    max_size=12,
)
_SAFE_PATH = st.lists(_PATH_SEGMENT, min_size=1, max_size=4).map("/".join)


# This is a pure, bounded property. Suppress only host-load timing noise; the
# generated inputs and all assertions remain unchanged.
@settings(suppress_health_check=[HealthCheck.too_slow])
@given(paths=st.lists(_SAFE_PATH, max_size=80), limit=st.integers(min_value=1, max_value=30))
def test_inferred_selection_is_bounded_unique_and_first_seen(
    paths: list[str], limit: int
) -> None:
    selection = infer_file_selection(
        memories=[{"source": "commit-a"}, {"source": "commit-a"}],
        paths_by_source={"commit-a": paths},
        repository_id=_REPOSITORY_ID,
        limit=limit,
    )

    expected = list(dict.fromkeys(paths))[:limit]
    assert [item.path for item in selection.items] == expected
    assert len(selection.items) <= limit
    assert all(item.source_commit_ids == ("commit-a",) for item in selection.items)
