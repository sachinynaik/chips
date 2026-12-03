from __future__ import annotations

from collections.abc import Mapping

import psycopg

from chips.compiler.fragility import FragilityInputs, fragility_inputs, fragility_score
from chips.compiler.file_selection import (
    FileSelection,
    infer_file_selection,
    is_admissible_repository_path,
)
from chips.harvester.repository_scope import RepositoryScope
from chips.harvester.storage import HarvesterReadStore, PostgresHarvesterStore
from chips.harvester.assay import assay_signal
from chips.harvester.defect_corpus import estimate_defect_density
from chips.harvester.yield_score import compute_yield_score
from chips.mcp.tools.diffs import get_diffs_for_scope as _get_diffs_for_scope
from chips.mcp.tools.memory import search_memory as _search_memory
from datetime import datetime, timezone


def retrieve_memories(
    conn: psycopg.Connection,
    embedding: list[float],
    scope: str | None = None,
    limit: int = 5,
    tenant_id: str | None = None,
    embedding_space: Mapping[str, object] | None = None,
) -> list[dict]:
    return _search_memory(
        conn,
        embedding,
        scope=scope,
        limit=limit,
        tenant_id=tenant_id,
        embedding_space=embedding_space,
    )


def candidate_file_paths_from_memories(
    conn: psycopg.Connection | HarvesterReadStore,
    memories: list[dict],
    *,
    limit: int = 30,
) -> list[str]:
    """Seed file candidates from semantic commit memories and raw Git truth."""
    if limit < 1:
        raise ValueError("limit must be at least one")
    sources = list(
        dict.fromkeys(
            str(memory["source"])
            for memory in memories
            if memory.get("source")
        )
    )
    if not sources:
        return []
    paths_by_source = _as_harvester_store(conn).files_for_commit_sources(sources)
    candidates: list[str] = []
    seen: set[str] = set()
    for source in sources:
        for path in paths_by_source.get(source, []):
            # F6: structural retrieval reads these from disk; admit them exactly
            # as the scoped selection does (infer_file_selection).
            if not is_admissible_repository_path(path):
                continue
            if path not in seen:
                candidates.append(path)
                seen.add(path)
                if len(candidates) == limit:
                    return candidates
    return candidates


def candidate_file_selection_from_memories(
    conn: psycopg.Connection | HarvesterReadStore,
    memories: list[dict],
    *,
    repository_scope: RepositoryScope,
    limit: int = 30,
) -> FileSelection:
    """Derive a source-linked candidate selection from scoped raw Git truth."""
    sources = list(
        dict.fromkeys(
            str(memory["source"])
            for memory in memories
            if memory.get("source")
        )
    )
    paths_by_source = (
        _as_harvester_store(conn, repository_scope=repository_scope).files_for_commit_sources(sources)
        if sources
        else {}
    )
    return infer_file_selection(
        memories=memories,
        paths_by_source=paths_by_source,
        repository_id=repository_scope.repository_id,
        limit=limit,
    )


def retrieve_file_signals(
    conn: psycopg.Connection | HarvesterReadStore,
    files: list[str],
    tenant_id: str | None = None,
) -> list[dict]:
    if not files:
        return []
    rows = _as_harvester_store(conn).file_signals_for_paths(files, tenant_id=tenant_id)
    results = []
    for row in rows:
        defect_density, defect_density_basis_nloc = estimate_defect_density(
            [row[0]],
            defect_count=row[4] or 0,
        )
        yield_score = compute_yield_score(
            churn_score=row[1],
            cochange_entropy=row[2],
            defect_history_count=row[4],
            defect_density=defect_density,
        )
        assay = assay_signal(
            source_kind="git_history",
            assayed_at=datetime.now(timezone.utc),
            code_version=None,
            observed_changed_at=row[6],
            dopants=[],
            churn_score=row[1],
            cochange_entropy=row[2],
        )
        results.append(
            {
                "file_path": row[0],
                "churn_score": row[1],
                "cochange_entropy": row[2],
                "generated_kind": row[3],
                "defect_history_count": row[4],
                "defect_density": defect_density,
                "defect_density_basis_nloc": defect_density_basis_nloc,
                "yield_score": yield_score,
                "assay": assay,
                "fragility": _fragility_score(row[1], row[2], row[4]),
                "fragility_inputs": _fragility_inputs(row[1], row[2], row[4]),
                "failure_count": row[5],
                "last_changed_at": row[6],
            }
        )
    return results


def _fragility_score(
    churn_score: float | None,
    cochange_entropy: float | None,
    defect_history_count: int | None,
) -> float:
    return fragility_score(churn_score, cochange_entropy, defect_history_count)


def _fragility_inputs(
    churn_score: float | None,
    cochange_entropy: float | None,
    defect_history_count: int | None,
) -> FragilityInputs:
    return fragility_inputs(churn_score, cochange_entropy, defect_history_count)


def retrieve_diffs(
    conn: psycopg.Connection,
    scope: str | None = None,
    limit: int = 10,
    tenant_id: str | None = None,
) -> list[dict]:
    return _get_diffs_for_scope(conn, scope=scope, limit=limit, tenant_id=tenant_id)["commits"]


def retrieve_cochanges(
    conn: psycopg.Connection | HarvesterReadStore,
    files: list[str],
    limit: int = 10,
    tenant_id: str | None = None,
) -> list[dict]:
    if not files:
        return []
    rows = _as_harvester_store(conn).cochanges_for_files(files, limit=limit, tenant_id=tenant_id)
    return [
        {"file_a": row[0], "file_b": row[1], "frequency": row[2], "last_seen_at": row[3]}
        for row in rows
    ]


def retrieve_related_tests(
    conn: psycopg.Connection | HarvesterReadStore,
    files: list[str],
    limit: int = 10,
    tenant_id: str | None = None,
) -> list[str]:
    """Return bounded test counterparts from existing co-change facts only.

    This is intentionally an association, not a test-discovery fallback: without
    selected code paths there is no query and therefore no guessed test context.
    """
    if not files:
        return []
    selected = set(files)
    rows = _as_harvester_store(conn).test_cochanges_for_files(
        files, limit=limit, tenant_id=tenant_id
    )
    frequencies: dict[str, int] = {}
    for file_a, file_b, frequency, _ in rows:
        counterpart = file_b if file_a in selected else file_a
        if (
            counterpart in selected
            or not _is_test_path(counterpart)
            or not is_admissible_repository_path(counterpart)
        ):
            continue
        frequencies[counterpart] = max(frequencies.get(counterpart, 0), frequency)
    return [
        path
        for path, _ in sorted(frequencies.items(), key=lambda item: (-item[1], item[0]))[
            :limit
        ]
    ]


def _is_test_path(path: str) -> bool:
    """Recognize conventional test roots without matching unrelated names."""
    name = path.rsplit("/", 1)[-1]
    return (
        path.startswith(("tests/", "test/"))
        or name.startswith("test_")
        or name.endswith("_test.py")
    )


def _as_harvester_store(
    conn: psycopg.Connection | HarvesterReadStore,
    *,
    repository_scope: RepositoryScope | None = None,
) -> HarvesterReadStore:
    if isinstance(conn, HarvesterReadStore):
        return conn
    return PostgresHarvesterStore(conn, repository_scope=repository_scope)
