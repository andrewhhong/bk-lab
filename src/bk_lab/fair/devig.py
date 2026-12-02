"""Vig (margin) removal: turn a book's prices for one complete market into fair probability *estimates*.

All methods take decimal odds for every outcome of a mutually exclusive, exhaustive market and return
probabilities summing to 1. With q_i = 1/d_i and S = sum(q_i) (the booksum, > 1 when there's margin):

  multiplicative  p_i = q_i / S
  additive        p_i = q_i - (S - 1)/n                        (can go negative on longshots, then clipped)
  power           p_i = q_i ** k, with k solving sum p_i = 1   (k > 1: removes more margin from longshots)
  shin            p_i = (sqrt(z^2 + 4(1-z) q_i^2 / S) - z) / (2(1-z)), z solving sum p_i = 1
                  (Shin 1991/1993; z ~ share of insider money; Štrumbelj 2014 found it best for 1X2)
  odds_ratio      p_i/(1-p_i) = (q_i/(1-q_i)) / c, c solving sum p_i = 1   (Cheung 2015)

All solvers use bisection: robust, and plenty fast at our scale.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

METHODS = ("multiplicative", "additive", "power", "shin", "odds_ratio")


def _bisect(f: Callable[[float], float], lo: float, hi: float, tol: float = 1e-12, iters: int = 200) -> float:
    flo = f(lo)
    for _ in range(iters):
        mid = (lo + hi) / 2
        fm = f(mid)
        if abs(fm) < tol or (hi - lo) < tol:
            return mid
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return (lo + hi) / 2


def _implied(decimals: Sequence[float]) -> list[float]:
    if len(decimals) < 2:
        raise ValueError("need at least two outcomes")
    if any(d is None or not math.isfinite(d) or d <= 1 for d in decimals):
        raise ValueError(f"invalid decimal odds: {decimals}")
    return [1 / d for d in decimals]


def multiplicative(decimals: Sequence[float]) -> list[float]:
    q = _implied(decimals)
    s = sum(q)
    return [x / s for x in q]


def additive(decimals: Sequence[float]) -> list[float]:
    q = _implied(decimals)
    m = (sum(q) - 1) / len(q)
    p = [max(x - m, 1e-9) for x in q]
    s = sum(p)
    return [x / s for x in p]


def power(decimals: Sequence[float]) -> list[float]:
    q = _implied(decimals)
    if abs(sum(q) - 1) < 1e-12:
        return q
    k = _bisect(lambda k: sum(x**k for x in q) - 1, 1e-6, 100.0)
    return [x**k for x in q]


def shin(decimals: Sequence[float]) -> list[float]:
    q = _implied(decimals)
    s = sum(q)
    if s <= 1:  # no margin (or negative, e.g. exchange best prices): Shin undefined -> normalise
        return [x / s for x in q]

    def probs(z: float) -> list[float]:
        return [(math.sqrt(z * z + 4 * (1 - z) * x * x / s) - z) / (2 * (1 - z)) for x in q]

    z = _bisect(lambda z: sum(probs(z)) - 1, 0.0, 0.999)
    return probs(z)


def shin_z(decimals: Sequence[float]) -> float:
    """Shin's z (estimated proportion of informed money). Diagnostic only."""
    q = _implied(decimals)
    s = sum(q)
    if s <= 1:
        return 0.0
    return _bisect(lambda z: sum((math.sqrt(z * z + 4 * (1 - z) * x * x / s) - z) / (2 * (1 - z)) for x in q) - 1,
                   0.0, 0.999)


def odds_ratio(decimals: Sequence[float]) -> list[float]:
    q = _implied(decimals)
    if any(x >= 1 for x in q):
        return multiplicative(decimals)

    def probs(c: float) -> list[float]:
        return [(x / (1 - x) / c) / (1 + x / (1 - x) / c) for x in q]

    c = _bisect(lambda c: sum(probs(c)) - 1, 1e-6, 1e6)
    return probs(c)


_FUNCS = {"multiplicative": multiplicative, "additive": additive, "power": power, "shin": shin,
          "odds_ratio": odds_ratio}


def devig(decimals: Sequence[float], method: str = "power") -> list[float]:
    try:
        return _FUNCS[method](decimals)
    except KeyError:
        raise ValueError(f"unknown method {method!r}; choose from {METHODS}") from None
