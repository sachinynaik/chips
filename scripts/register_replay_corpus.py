"""Create a canonical registration manifest for a historical replay corpus."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from chips.evaluation.replay import build_corpus_manifest, load_corpus


def _manifest_payload(corpus: Path) -> dict[str, object]:
    manifest = build_corpus_manifest(load_corpus(corpus))
    return {
        "schema_version": manifest.schema_version,
        "task_ids": list(manifest.task_ids),
        "fingerprint": manifest.fingerprint,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path, help="JSONL historical-task corpus")
    parser.add_argument("output", type=Path, help="new JSON manifest path")
    args = parser.parse_args()

    if args.output.exists():
        parser.error(f"output already exists: {args.output}")
    if not args.corpus.is_file():
        parser.error(f"corpus does not exist: {args.corpus}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(_manifest_payload(args.corpus), indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
