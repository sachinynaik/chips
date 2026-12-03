"""Explicit operator entrypoint for the file-signals forward usefulness pilot."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from typing import Any

import psycopg

from chips.evaluation.execution import _observe_changed_paths
from chips.evaluation.forward_file_signals_plan import make_file_signals_forward_task
from chips.evaluation.forward_pilot_cli import (
    build_forward_pilot_config,
    parse_forward_pilot_args,
)
from chips.evaluation.forward_file_signals_runner import (
    ForwardFileSignalsPilotConfig,
    run_file_signals_forward_pilot,
)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    return parse_forward_pilot_args(argv, description=__doc__)


def build_config(args: argparse.Namespace) -> ForwardFileSignalsPilotConfig:
    return build_forward_pilot_config(
        args,
        make_task=make_file_signals_forward_task,
        harness_task="file-signals-v1",
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    config = build_config(args)

    def connection_factory() -> Any:
        return psycopg.connect(args.database_url)

    result = run_file_signals_forward_pilot(
        config,
        connection_factory=connection_factory,
        observe_changed_paths=_observe_changed_paths,
    )
    print(f"brief_artifact_id={result.persistence.brief_artifact_id}")
    print(f"pilot_artifact_id={result.persistence.pilot_artifact_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
