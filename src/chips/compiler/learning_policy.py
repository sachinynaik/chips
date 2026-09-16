"""Versioned, deterministic policy for reversible memory reinforcement."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True)
class LearningPolicy:
    """The complete reward contract that a learning replay must persist."""

    version: str
    outcome_weights: Mapping[str, float]

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError("learning policy version must not be empty")
        weights = dict(self.outcome_weights)
        if set(weights) != {"accepted"}:
            raise ValueError("learning policy may define only an accepted outcome weight")
        weight = weights["accepted"]
        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            raise ValueError("accepted outcome weight must be a finite positive number")
        if not isfinite(float(weight)) or float(weight) <= 0:
            raise ValueError("accepted outcome weight must be a finite positive number")
        object.__setattr__(self, "outcome_weights", MappingProxyType({"accepted": float(weight)}))

    def reward_for(self, outcome: str) -> float | None:
        """Return a reward only for the verifier-derived accepted state."""
        return self.outcome_weights.get(outcome)

    def snapshot(self) -> dict[str, object]:
        """Return a JSON-ready immutable-policy snapshot for durable replay."""
        return {
            "version": self.version,
            "outcome_weights": dict(self.outcome_weights),
        }


DEFAULT_LEARNING_POLICY = LearningPolicy(
    version="memory-feedback-v1",
    outcome_weights={"accepted": 0.05},
)
