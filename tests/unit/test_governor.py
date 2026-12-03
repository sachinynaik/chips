from chips.compiler.governor import evaluate


def test_high_confidence_governor_skips_only_broad_diffs() -> None:
    decision = evaluate(
        [
            {"similarity": 0.9},
            {"similarity": 0.8},
            {"similarity": 0.85},
        ]
    )

    assert decision.triggered is True
    assert decision.skipped_sources == ["diffs"]
    assert "skipping diffs" in decision.reason
