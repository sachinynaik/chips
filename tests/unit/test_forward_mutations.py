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
        observed.append(mutated.read_text(encoding="utf-8"))
        return CompletedProcess(command, 1, stdout="", stderr="property failed")

    results = run_targeted_mutations(
        arm,
        evaluator_command=("python", "evaluator.py"),
        mutations=(mutation,),
        run_process=run_process,
    )

    assert arm.joinpath("src", "chips", "module.py").read_text(encoding="utf-8") == "before"
    assert observed == ["after"]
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
