"""Calibration scoring for fair-probability *estimates* against realised outcomes.

Generic: a "market" is the list of decimal odds for every outcome of one event; an "outcome" is the index of
the outcome that happened. Works for 2-way (totals, spreads, moneylines) and 3-way (1X2) markets alike.

  log loss   mean of -ln p[outcome]                         (lower is better; the proper score we rank by)
  Brier      mean of sum_k (p_k - 1[k == outcome])^2         (multi-class form; 2-way = 2x the binary Brier)

Comparisons between methods are *paired*: the same events are scored by both methods, so we test the mean
per-event difference in log loss with its standard error (t = mean / (sd / sqrt(n))). Per-event differences
between de-vig methods are small and highly correlated, so the paired test is far more powerful than comparing
two independent means.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from bk_lab.fair import devig

EPS = 1e-15


def _clip(p: float) -> float:
    return min(max(p, EPS), 1 - EPS)


def log_losses(probs: Sequence[Sequence[float]], outcomes: Sequence[int]) -> list[float]:
    """Per-event log loss -ln p[outcome]."""
    if len(probs) != len(outcomes):
        raise ValueError("probs and outcomes differ in length")
    return [-math.log(_clip(p[o])) for p, o in zip(probs, outcomes, strict=True)]


def log_loss(probs: Sequence[Sequence[float]], outcomes: Sequence[int]) -> float:
    ll = log_losses(probs, outcomes)
    if not ll:
        raise ValueError("no events")
    return sum(ll) / len(ll)


def brier_scores(probs: Sequence[Sequence[float]], outcomes: Sequence[int]) -> list[float]:
    """Per-event multi-class Brier score sum_k (p_k - y_k)^2."""
    if len(probs) != len(outcomes):
        raise ValueError("probs and outcomes differ in length")
    return [sum((pk - (1.0 if k == o else 0.0)) ** 2 for k, pk in enumerate(p))
            for p, o in zip(probs, outcomes, strict=True)]


def brier(probs: Sequence[Sequence[float]], outcomes: Sequence[int]) -> float:
    b = brier_scores(probs, outcomes)
    if not b:
        raise ValueError("no events")
    return sum(b) / len(b)


def mean_se(xs: Sequence[float]) -> tuple[float, float]:
    """Mean and its standard error (sample sd / sqrt(n))."""
    n = len(xs)
    if n == 0:
        raise ValueError("empty sample")
    m = sum(xs) / n
    if n == 1:
        return m, float("nan")
    var = sum((x - m) ** 2 for x in xs) / (n - 1)
    return m, math.sqrt(var / n)


@dataclass(frozen=True)
class PairedComparison:
    n: int
    mean_diff: float  # mean of (a - b); for losses, negative means a is better
    se: float
    t: float

    @property
    def significant(self) -> bool:
        """|t| >= 2, roughly a two-sided 95% test (n is large here, so normal approx is fine)."""
        return math.isfinite(self.t) and abs(self.t) >= 2


def paired_comparison(a: Sequence[float], b: Sequence[float]) -> PairedComparison:
    """Paired test of per-event losses a vs b (same events, same order)."""
    if len(a) != len(b):
        raise ValueError("paired samples differ in length")
    d = [x - y for x, y in zip(a, b, strict=True)]
    m, se = mean_se(d)
    if se == 0 or not math.isfinite(se):
        t = 0.0 if m == 0 else math.copysign(math.inf, m)
    else:
        t = m / se
    return PairedComparison(n=len(d), mean_diff=m, se=se, t=t)


@dataclass(frozen=True)
class CalibrationBin:
    lo: float
    hi: float
    n: int
    mean_pred: float
    observed: float
    se: float  # binomial SE of the observed rate if the bin were perfectly calibrated: sqrt(p(1-p)/n)

    @property
    def z(self) -> float:
        return (self.observed - self.mean_pred) / self.se if self.se > 0 else float("nan")


DEFAULT_EDGES = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)


def calibration_table(
    preds: Sequence[float],
    hits: Sequence[int | bool],
    edges: Sequence[float] = DEFAULT_EDGES,
    keys: Sequence[float] | None = None,
) -> list[CalibrationBin]:
    """Bucket binary predictions and compare mean predicted probability with the observed hit rate.

    Bins are [lo, hi) except the last, which is closed. By default events are bucketed by their prediction;
    pass `keys` to bucket by something else (e.g. raw implied probability or decimal odds) while still
    reporting the mean prediction per bucket. Empty bins are omitted.
    """
    if len(preds) != len(hits):
        raise ValueError("preds and hits differ in length")
    keys = preds if keys is None else keys
    if len(keys) != len(preds):
        raise ValueError("keys and preds differ in length")
    out = []
    last = len(edges) - 2
    for i, (lo, hi) in enumerate(itertools.pairwise(edges)):
        idx = [j for j, k in enumerate(keys) if lo <= k < hi or (i == last and k == hi)]
        if not idx:
            continue
        n = len(idx)
        mp = sum(preds[j] for j in idx) / n
        obs = sum(1 for j in idx if hits[j]) / n
        out.append(CalibrationBin(lo, hi, n, mp, obs, math.sqrt(max(mp * (1 - mp), 0.0) / n)))
    return out


def flatten(probs: Sequence[Sequence[float]], outcomes: Sequence[int]) -> tuple[list[float], list[int]]:
    """One (prob, hit) pair per outcome per event, for calibration tables over all selections."""
    ps, hs = [], []
    for p, o in zip(probs, outcomes, strict=True):
        for k, pk in enumerate(p):
            ps.append(pk)
            hs.append(1 if k == o else 0)
    return ps, hs


@dataclass
class MethodResult:
    method: str
    n: int
    log_loss: float
    brier: float
    log_losses: list[float]
    brier_scores: list[float]
    probs: list[list[float]]


def evaluate_methods(
    markets: Sequence[Sequence[float]],
    outcomes: Sequence[int],
    methods: Sequence[str] = devig.METHODS,
    devig_fn: Callable[[Sequence[float], str], list[float]] = devig.devig,
) -> dict[str, MethodResult]:
    """De-vig every market with each method and score the fair probabilities against outcomes."""
    if len(markets) != len(outcomes):
        raise ValueError("markets and outcomes differ in length")
    if not markets:
        raise ValueError("no markets")
    out = {}
    for m in methods:
        probs = [devig_fn(d, m) for d in markets]
        ll = log_losses(probs, outcomes)
        bs = brier_scores(probs, outcomes)
        out[m] = MethodResult(m, len(probs), sum(ll) / len(ll), sum(bs) / len(bs), ll, bs, probs)
    return out


def compare_to_baseline(results: dict[str, MethodResult], baseline: str = "multiplicative"
                        ) -> dict[str, PairedComparison]:
    """Paired log-loss differences (method - baseline) for every method."""
    base = results[baseline].log_losses
    return {m: paired_comparison(r.log_losses, base) for m, r in results.items()}
