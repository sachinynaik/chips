"""Shared active-lease safety contract for harvester execution and recovery."""

from __future__ import annotations

import math
from numbers import Real


DEFAULT_ACTIVE_LEASE_TIMEOUT_SECONDS = 5 * 60.0


def validate_active_lease_timeout(value: float) -> float:
    """Return a finite, positive lease duration or fail before work starts."""
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError("active lease timeout must be a positive finite number")
    timeout = float(value)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("active lease timeout must be a positive finite number")
    return timeout
