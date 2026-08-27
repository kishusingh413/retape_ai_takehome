"""Money rounding helpers."""

from __future__ import annotations

import math


def round_half_up(value: float) -> int:
    """Round half away from zero (not Python banker's rounding)."""
    if value >= 0:
        return int(math.floor(value + 0.5))
    return int(math.ceil(value - 0.5))
