"""Export local Git accepted-fix candidates that need an independent task source."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from chips.evaluation.git_candidates import read_git_log_candidates


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", type=Path, default=Path.cwd())
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()

    candidates = read_git_log_candidates(arguments.repository, limit=arguments.limit)
    lines = [
        json.dumps(
            {
                "status": candidate.status,
                "accepted_revision": candidate.accepted_revision,
                "parent_revision": candidate.parent_revision,
                "subject": candidate.subject,
                "changed_paths": candidate.changed_paths,
                "relevant_tests": candidate.relevant_tests,
            },
            sort_keys=True,
        )
        for candidate in candidates
    ]
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    print(f"Exported {len(candidates)} candidates to {arguments.output}")


if __name__ == "__main__":
    main()
