"""Calibration stops before a second arm when measurement is untrustworthy."""

from __future__ import annotations

import json

from chips.evaluation.forward_calibration import (
    CalibrationProcessOutput,
    calibration_prompts,
    run_calibration,
)


_DIGEST = "a" * 64


def _output(
    *,
    answer: str = _DIGEST,
    cached: int = 40,
    usage: bool = True,
    completed: bool = True,
    returncode: int = 0,
    timed_out: bool = False,
) -> CalibrationProcessOutput:
    events = [
        {"type": "thread.started", "thread_id": "test"},
        {"type": "item.completed", "item": {"type": "command_execution", "exit_code": 0}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": answer}},
    ]
    if completed:
        event: dict[str, object] = {"type": "turn.completed"}
        if usage:
            event["usage"] = {
                "input_tokens": 100,
                "cached_input_tokens": cached,
                "output_tokens": 5,
            }
        events.append(event)
    return CalibrationProcessOutput(
        stdout="\n".join(json.dumps(event) for event in events),
        stderr="",
        returncode=returncode,
        elapsed_seconds=2.0,
        timed_out=timed_out,
    )


def test_prompts_differ_only_by_delimited_synthetic_brief() -> None:
    baseline, treatment = calibration_prompts()
    assert treatment.startswith(baseline + "\n\n<calibration-brief>\n")
    assert len(treatment.encode("utf-8")) > 8000
    assert "synthetic_transport_calibration" in treatment


def test_two_valid_arms_pass_with_recomputed_uncached_usage() -> None:
    prompts: list[str] = []

    def run(prompt: str, timeout: float) -> CalibrationProcessOutput:
        assert timeout == 120
        prompts.append(prompt)
        return _output()

    report, raw = run_calibration(expected_digest=_DIGEST, run_process=run)
    assert report["status"] == "passed"
    assert len(prompts) == 2
    assert set(raw) == {"baseline", "synthetic_brief"}
    assert all(arm["uncached_input_tokens"] == 60 for arm in report["arms"])
    assert all(arm["tool_calls"] == 1 for arm in report["arms"])


def test_first_arm_timeout_stops_before_treatment() -> None:
    calls = 0

    def run(_prompt: str, _timeout: float) -> CalibrationProcessOutput:
        nonlocal calls
        calls += 1
        return _output(completed=False, returncode=124, timed_out=True)

    report, raw = run_calibration(expected_digest=_DIGEST, run_process=run)
    assert calls == 1
    assert set(raw) == {"baseline"}
    assert report["status"] == "stopped"
    assert report["skipped_arms"] == ["synthetic_brief"]
    assert "timeout" in report["arms"][0]["errors"]


def test_missing_usage_stops_before_treatment() -> None:
    calls = 0

    def run(_prompt: str, _timeout: float) -> CalibrationProcessOutput:
        nonlocal calls
        calls += 1
        return _output(usage=False)

    report, _ = run_calibration(expected_digest=_DIGEST, run_process=run)
    assert calls == 1
    assert "missing_usage" in report["arms"][0]["errors"]


def test_wrong_answer_stops_before_treatment() -> None:
    report, _ = run_calibration(
        expected_digest=_DIGEST,
        run_process=lambda _prompt, _timeout: _output(answer="wrong"),
    )
    assert report["skipped_arms"] == ["synthetic_brief"]
    assert "wrong_answer" in report["arms"][0]["errors"]


def test_impossible_cached_usage_is_rejected() -> None:
    report, _ = run_calibration(
        expected_digest=_DIGEST,
        run_process=lambda _prompt, _timeout: _output(cached=101),
    )
    assert "impossible_cache" in report["arms"][0]["errors"]


def test_timeout_above_cap_is_rejected_before_launch() -> None:
    calls = 0

    def run(_prompt: str, _timeout: float) -> CalibrationProcessOutput:
        nonlocal calls
        calls += 1
        return _output()

    try:
        run_calibration(expected_digest=_DIGEST, run_process=run, timeout_seconds=121)
    except ValueError as error:
        assert "120" in str(error)
    else:
        raise AssertionError("expected timeout cap rejection")
    assert calls == 0
