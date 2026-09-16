from __future__ import annotations

from chips.harvester.enrichment.models import AnalyzerStatus

class RefactoringDetector:
    """Stub. Full implementation requires RefactoringMiner (JVM)."""

    def __init__(self) -> None:
        self._last_status = AnalyzerStatus.SKIPPED.value

    @property
    def last_status(self) -> str:
        return self._last_status

    def detect(self, diff_content: str) -> str | None:
        self._last_status = AnalyzerStatus.SKIPPED.value
        if not diff_content.strip():
            return None
        self._last_status = AnalyzerStatus.NOT_INSTALLED.value
        return None
