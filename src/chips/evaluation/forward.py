"""Future-task usefulness-pilot contracts with no post-task truth.

These types intentionally do not share the historical replay model.  A forward
pilot can bind a normal task and its persisted CHIPS brief to deterministic
verification evidence, but cannot represent an accepted patch or revision.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from chips.compiler.models import ContextBrief
from chips.compiler.verification import VerificationResult


def _names_path(text: str, path: str) -> bool:
    """True when ``text`` names ``path`` as a whole path, not as part of a longer one.

    "a.py" is not named by "data.py", and "src/x" is not named by "src/x_old.py";
    surrounding whitespace, quotes, backticks, brackets and sentence punctuation
    are boundaries.
    """
    pattern = rf"(?<![\w./-]){re.escape(path)}(?![\w/-]|\.\w)"
    return re.search(pattern, text) is not None


def _require_nonblank(value: str, *, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} is required")


def _validate_artifact_ids(
    artifact_ids: tuple[str, ...], *, field_name: str, required: bool = False
) -> tuple[str, ...]:
    if required and not artifact_ids:
        raise ValueError(f"{field_name} are required")
    if any(not isinstance(artifact_id, str) or not artifact_id.strip() for artifact_id in artifact_ids):
        raise ValueError(f"{field_name} must not contain blank IDs")
    if len(set(artifact_ids)) != len(artifact_ids):
        raise ValueError(f"{field_name} must not contain duplicate IDs")
    return artifact_ids


@dataclass(frozen=True, slots=True)
class ForwardTask:
    """A prospective user task with no accepted-change evaluation truth."""

    task_id: str
    task_text: str
    base_revision: str
    acceptance_contract_artifact_id: str
    task_kind: str
    source_refs: tuple[str, ...]
    source_paths: tuple[str, ...] = ()
    requires_property_evidence: bool = False
    requires_mutation_evidence: bool = False
    brief_relevance_anchors: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for field_name in (
            "task_id",
            "task_text",
            "base_revision",
            "acceptance_contract_artifact_id",
            "task_kind",
        ):
            _require_nonblank(getattr(self, field_name), field_name=field_name)
        _validate_artifact_ids(self.source_refs, field_name="source_refs", required=True)
        normalized_paths = tuple(path.replace("\\", "/").strip() for path in self.source_paths)
        if (
            any(not path or path.startswith("/") or ".." in path.split("/") for path in normalized_paths)
            or len(set(normalized_paths)) != len(normalized_paths)
        ):
            raise ValueError("source_paths must contain unique nonblank relative paths")
        # Pre-registration rule (L15/E1): a source path is admissible only when
        # the task text itself names it, so it can never be copied from the
        # accepted patch (evaluation truth).
        normalized_text = self.task_text.replace("\\", "/")
        if any(not _names_path(normalized_text, path) for path in normalized_paths):
            raise ValueError("source_paths must be named verbatim in task_text")
        normalized_anchors = tuple(" ".join(anchor.casefold().split()) for anchor in self.brief_relevance_anchors)
        if any(not anchor for anchor in normalized_anchors) or len(set(normalized_anchors)) != len(normalized_anchors):
            raise ValueError("brief_relevance_anchors must contain unique nonblank values")
        if type(self.requires_property_evidence) is not bool:
            raise ValueError("requires_property_evidence must be a bool")
        if type(self.requires_mutation_evidence) is not bool:
            raise ValueError("requires_mutation_evidence must be a bool")


@dataclass(frozen=True, slots=True)
class PersistedBrief:
    """An immutable brief artifact bound to the task revision it was compiled for."""

    task: ForwardTask
    brief: ContextBrief
    base_revision: str
    brief_artifact_id: str
    compiler_revision: str | None = None
    compiler_build_identity: str | None = None

    def __post_init__(self) -> None:
        if self.brief.task != self.task.task_text:
            raise ValueError("brief task_text must match the forward task")
        if self.base_revision != self.task.base_revision:
            raise ValueError("base_revision must match the forward task")
        if self.compiler_revision is not None and self.compiler_revision != self.task.base_revision:
            raise ValueError("compiler_revision must match the forward task base_revision")
        if self.compiler_build_identity is not None:
            if re.fullmatch(r"sha256:[0-9a-f]{64}", self.compiler_build_identity) is None:
                raise ValueError("compiler_build_identity must be a SHA-256 identity")
            if self.compiler_revision is not None:
                raise ValueError("compiler revision and build identity are alternative provenance")
        expected_artifact_id = f"brief:{self.brief.brief_id}"
        if self.brief_artifact_id != expected_artifact_id:
            raise ValueError("brief_artifact_id must match the ContextBrief identity")


@dataclass(frozen=True, slots=True)
class ForwardVerificationEvidence:
    """Lossless deterministic evidence used to evaluate one forward pilot task."""

    verification: VerificationResult
    property_test_artifact_ids: tuple[str, ...] = ()
    mutation_test_artifact_ids: tuple[str, ...] = ()
    changed_path_artifact_id: str = ""

    def __post_init__(self) -> None:
        _validate_artifact_ids(
            self.property_test_artifact_ids,
            field_name="property_test_artifact_ids",
        )
        _validate_artifact_ids(
            self.mutation_test_artifact_ids,
            field_name="mutation_test_artifact_ids",
        )
        all_test_artifact_ids = (
            self.property_test_artifact_ids + self.mutation_test_artifact_ids
        )
        if len(set(all_test_artifact_ids)) != len(all_test_artifact_ids):
            raise ValueError("property and mutation evidence must not contain duplicate IDs")
        _require_nonblank(
            self.changed_path_artifact_id,
            field_name="changed_path_artifact_id",
        )
        cited_artifact_ids = {
            artifact_id
            for check in self.verification.checks
            for artifact_id in check.source_artifact_ids
        }
        uncited = set(all_test_artifact_ids).difference(cited_artifact_ids)
        if uncited:
            raise ValueError("property and mutation evidence must be cited by a verifier check")

    def is_accepted_for(self, task: ForwardTask) -> bool:
        """Return acceptance only from an accepted deterministic verification result.

        The changed-path artifact provides provenance only; it never changes this
        outcome.  Task-declared property/mutation requirements fail closed.
        """

        if self.verification.outcome != "accepted":
            return False
        if task.requires_property_evidence and not self.property_test_artifact_ids:
            return False
        if task.requires_mutation_evidence and not self.mutation_test_artifact_ids:
            return False
        return True
