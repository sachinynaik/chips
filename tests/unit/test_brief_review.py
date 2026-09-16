from uuid import uuid4

import pytest

from chips.compiler.models import BriefReview


def _review(**overrides: object) -> BriefReview:
    fields: dict[str, object] = {
        "brief_id": uuid4(),
        "reviewer": "codex",
        "verdict": "useful",
        "relevance": 5,
        "completeness": 4,
        "clarity": 5,
        "constraint_safety": 5,
    }
    fields.update(overrides)
    return BriefReview(**fields)  # type: ignore[arg-type]


def test_brief_review_is_advisory_quality_record() -> None:
    review = _review(cited_evidence_ids=("find:abc", "struct:module.py#run"))

    assert review.quality_score == 4.75
    assert review.verdict == "useful"


@pytest.mark.parametrize("field", ["relevance", "completeness", "clarity", "constraint_safety"])
def test_brief_review_rejects_ratings_outside_one_to_five(field: str) -> None:
    with pytest.raises(ValueError, match=field):
        _review(**{field: 6})


def test_brief_review_rejects_duplicate_or_empty_evidence_citations() -> None:
    with pytest.raises(ValueError, match="unique"):
        _review(cited_evidence_ids=("find:abc", "find:abc"))
    with pytest.raises(ValueError, match="must not be empty"):
        _review(cited_evidence_ids=("",))


@pytest.mark.parametrize("verdict", ["needs_revision", "unsafe"])
def test_non_useful_brief_review_requires_an_explanation(verdict: str) -> None:
    with pytest.raises(ValueError, match="must explain"):
        _review(verdict=verdict)


def test_brief_review_rejects_empty_reviewer_and_boolean_rating() -> None:
    with pytest.raises(ValueError, match="reviewer"):
        _review(reviewer="  ")
    with pytest.raises(ValueError, match="relevance"):
        _review(relevance=True)
