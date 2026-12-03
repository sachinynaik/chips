from __future__ import annotations
import subprocess

from chips.harvester.enrichment.models import AnalyzerStatus


class GitDiffFetcher:
    def __init__(self, repo_path: str) -> None:
        self._repo_path = repo_path
        self._last_status: str = AnalyzerStatus.SKIPPED.value

    @property
    def last_status(self) -> str:
        return self._last_status

    def fetch(self, sha: str) -> tuple[str, list[str]]:
        """Returns (diff_content, hunk_headers). Graceful empty on any failure."""
        self._last_status = AnalyzerStatus.SKIPPED.value
        try:
            result = subprocess.run(
                ["git", "show", sha],
                cwd=self._repo_path,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode != 0:
                self._last_status = AnalyzerStatus.FAILED.value
                return "", []
            self._last_status = AnalyzerStatus.OK.value
            return self._parse(result.stdout)
        except FileNotFoundError:
            self._last_status = AnalyzerStatus.NOT_INSTALLED.value
            return "", []
        except Exception:
            self._last_status = AnalyzerStatus.FAILED.value
            return "", []

    def _parse(self, raw: str) -> tuple[str, list[str]]:
        hunk_headers = []
        for line in raw.splitlines():
            if line.startswith("@@"):
                parts = line.split("@@")
                if len(parts) >= 3:
                    context = parts[2].strip()
                    if context:
                        hunk_headers.append(context)
        return raw, hunk_headers
