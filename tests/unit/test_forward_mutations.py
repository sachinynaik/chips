from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess

from chips.evaluation.forward_mutations import (
    TargetedMutation,
    file_signal_contract_mutations,
    run_targeted_mutations,
)


def test_file_signal_contract_declares_all_precommitted_mutations() -> None:
    assert [mutation.mutation_id for mutation in file_signal_contract_mutations()] == [
        "no-candidate-status",
            "governor-file-signal-omission",
        "mcp-file-signals-omission",
        "snapshot-unknown-status-coercion",
    ]


def test_mutation_runner_uses_isolated_copies_and_preserves_the_arm_source(tmp_path: Path) -> None:
    arm = tmp_path / "arm"
    source = arm / "src" / "chips" / "module.py"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("before", encoding="utf-8")
    arm.joinpath("unrelated-large-artifact").write_text("must not be copied", encoding="utf-8")
    mutation = TargetedMutation("flip", "src/chips/module.py", "before", "after")
    observed: list[str] = []

    def run_process(command, **kwargs):
        mutated = Path(kwargs["cwd"]) / "src" / "chips" / "module.py"
        assert not Path(kwargs["cwd"]).joinpath("unrelated-large-artifact").exists()
        text = mutated.read_text(encoding="utf-8")
        observed.append(text)
        if text == "before":  # E4: the unmutated control must pass
            return CompletedProcess(command, 0, stdout="", stderr="")
        return CompletedProcess(command, 1, stdout="", stderr="AssertionError: property failed")

    results = run_targeted_mutations(
        arm,
        evaluator_command=("python", "evaluator.py"),
        mutations=(mutation,),
        run_process=run_process,
    )

    assert arm.joinpath("src", "chips", "module.py").read_text(encoding="utf-8") == "before"
    assert observed == ["before", "after"]
    assert results[0].mutation_id == "flip"
    assert results[0].killed is True


def test_mutation_runner_rejects_missing_or_ambiguous_anchors(tmp_path: Path) -> None:
    arm = tmp_path / "arm"
    source = arm / "src" / "chips" / "module.py"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("anchor anchor", encoding="utf-8")

    for anchor in ("missing", "anchor"):
        try:
            run_targeted_mutations(
                arm,
                evaluator_command=("python", "evaluator.py"),
                mutations=(TargetedMutation("bad", "src/chips/module.py", anchor, "replacement"),),
            )
        except ValueError as error:
            assert "anchor" in str(error)
        else:
            raise AssertionError("ambiguous or missing anchors must fail closed")


# ── E4: an unmutated control must pass, and only assertion failures kill ────

def _arm(tmp_path: Path) -> Path:
    import uuid

    arm = tmp_path / uuid.uuid4().hex / "arm"
    source = arm / "src" / "chips" / "module.py"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("before", encoding="utf-8")
    return arm


def test_failing_unmutated_control_makes_every_kill_meaningless(tmp_path: Path) -> None:
    import pytest

    from chips.evaluation.forward_mutations import MutationControlFailed

    with pytest.raises(MutationControlFailed, match="unmutated"):
        run_targeted_mutations(
            _arm(tmp_path),
            evaluator_command=("python", "evaluator.py"),
            mutations=(TargetedMutation("flip", "src/chips/module.py", "before", "after"),),
            run_process=lambda command, **kw: CompletedProcess(command, 1, stdout="", stderr="KeyError: CHIPS_DB_URL"),
        )


def test_a_crash_that_is_not_an_assertion_failure_does_not_count_as_a_kill(tmp_path: Path) -> None:
    def run_process(command, **kwargs):
        text = (Path(kwargs["cwd"]) / "src" / "chips" / "module.py").read_text(encoding="utf-8")
        if text == "before":
            return CompletedProcess(command, 0, stdout="", stderr="")
        return CompletedProcess(command, 1, stdout="", stderr="ImportError: cannot import name x")

    results = run_targeted_mutations(
        _arm(tmp_path),
        evaluator_command=("python", "evaluator.py"),
        mutations=(TargetedMutation("flip", "src/chips/module.py", "before", "after"),),
        run_process=run_process,
    )
    assert results[0].killed is False
    assert results[0].exit_code == 1


def test_a_pytest_failure_counts_as_a_kill(tmp_path: Path) -> None:
    def run_process(command, **kwargs):
        text = (Path(kwargs["cwd"]) / "src" / "chips" / "module.py").read_text(encoding="utf-8")
        if text == "before":
            return CompletedProcess(command, 0, stdout="1 passed", stderr="")
        return CompletedProcess(command, 1, stdout="1 failed, 2 passed in 0.1s", stderr="")

    results = run_targeted_mutations(
        _arm(tmp_path),
        evaluator_command=("python", "-m", "pytest"),
        mutations=(TargetedMutation("flip", "src/chips/module.py", "before", "after"),),
        run_process=run_process,
    )
    assert results[0].killed is True
