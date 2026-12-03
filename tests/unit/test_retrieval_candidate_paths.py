from __future__ import annotations

from chips.compiler.retrieval import (
    candidate_file_paths_from_memories,
    candidate_file_selection_from_memories,
)
from chips.harvester.repository_scope import RepositoryScope


class _CandidateStore:
    def __init__(self) -> None:
        self.sources: list[str] | None = None

    def file_signals_for_paths(self, files, tenant_id=None):
        return []

    def cochanges_for_files(self, files, limit=10, tenant_id=None):
        return []

    def test_cochanges_for_files(self, files, limit=10, tenant_id=None):
        return []

    def files_for_commit_sources(self, sources):
        self.sources = sources
        return {
            "sha-auth": ["src/auth.py", "tests/test_auth.py"],
            "sha-api": ["src/api.py", "src/auth.py"],
        }


def test_candidate_paths_follow_semantic_memory_source_order_and_deduplicate() -> None:
    store = _CandidateStore()
    paths = candidate_file_paths_from_memories(
        store,
        [
            {"source": "sha-auth"},
            {"source": "sha-api"},
            {"source": "sha-auth"},
            {"source": None},
        ],
        limit=3,
    )

    assert store.sources == ["sha-auth", "sha-api"]
    assert paths == ["src/auth.py", "tests/test_auth.py", "src/api.py"]


def test_candidate_selection_keeps_repository_and_commit_provenance() -> None:
    store = _CandidateStore()
    scope = RepositoryScope.from_values(
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        tenant_id="tenant-a",
    )

    selection = candidate_file_selection_from_memories(
        store,
        [{"source": "sha-auth"}, {"source": "sha-api"}],
        repository_scope=scope,
        limit=3,
    )

    assert selection.repository_id == scope.repository_id
    assert [item.path for item in selection.items] == [
        "src/auth.py",
        "tests/test_auth.py",
        "src/api.py",
    ]
    assert selection.items[0].source_commit_ids == ("sha-auth", "sha-api")
    assert selection.items[1].source_commit_ids == ("sha-auth",)


class _UnsafeCandidateStore(_CandidateStore):
    def files_for_commit_sources(self, sources):
        self.sources = sources
        return {
            "sha-bad": [
                "/etc/outside.py",
                "../outside.py",
                "src/../../outside.py",
                "C:/outside.py",
                "src\\outside.py",
                "src/ok.py",
                "src/also_ok.py",
            ],
        }


def test_unscoped_candidate_paths_pass_the_same_admission_as_scoped() -> None:
    # F6: these paths are read from disk by structural retrieval, which joins a
    # relative path onto the source root and reads an absolute one as given.
    # The scoped branch drops inadmissible paths; the unscoped one must too,
    # and a dropped path must not use up the candidate limit.
    paths = candidate_file_paths_from_memories(
        _UnsafeCandidateStore(),
        [{"source": "sha-bad"}],
        limit=2,
    )

    assert paths == ["src/ok.py", "src/also_ok.py"]


def test_candidate_paths_ignore_memories_without_commit_sources() -> None:
    store = _CandidateStore()

    assert candidate_file_paths_from_memories(store, [{"source": None}, {}]) == []
    assert store.sources is None
