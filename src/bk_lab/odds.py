"""Odds/probability conversions. Pure functions; everything that touches money or probability is tested."""

from __future__ import annotations

import math


def american_to_decimal(american: float) -> float:
    """+150 -> 2.5, -200 -> 1.5. American odds in (-100, 100) are invalid."""
    a = float(american)
    if -100 < a < 100:
        raise ValueError(f"invalid American odds: {american}")
    return 1 + a / 100 if a > 0 else 1 + 100 / -a


def decimal_to_american(decimal: float) -> float:
    d = float(decimal)
    if d <= 1:
        raise ValueError(f"decimal odds must be > 1: {decimal}")
    return (d - 1) * 100 if d >= 2 else -100 / (d - 1)


def decimal_to_prob(decimal: float) -> float:
    """Raw implied probability (includes vig)."""
    if decimal <= 1:
        raise ValueError(f"decimal odds must be > 1: {decimal}")
    return 1 / decimal


def prob_to_decimal(prob: float) -> float:
    if not 0 < prob < 1:
        raise ValueError(f"probability must be in (0,1): {prob}")
    return 1 / prob


def american_to_prob(american: float) -> float:
    return decimal_to_prob(american_to_decimal(american))


def overround(decimals: list[float]) -> float:
    """Sum of implied probabilities minus 1 (the book's margin), e.g. -110/-110 -> 0.0476."""
    return sum(1 / d for d in decimals) - 1


def ev(prob: float, decimal: float) -> float:
    """Expected profit per 1 unit staked at `decimal` given true win probability `prob`."""
    return prob * decimal - 1


def is_finite_price(x: float | None) -> bool:
    return x is not None and math.isfinite(x) and x > 1
