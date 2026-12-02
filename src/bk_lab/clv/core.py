"""CLV math and significance. Pure functions (tested).

Definitions (docs/research/clv-and-sharp-close.md):
  clv      = p_close * d_taken - 1        expected profit per $1 if the no-vig close is the true probability
             (== d_taken / d_close_fair - 1)
  clv_pp   = p_close - 1/d_taken          probability points beaten (vs the raw price taken)
  clv_log  = log(d_taken * p_close)       additive across bets
  beat     = clv > 0

Significance: one-sample t on per-bet CLV and, because bets on the same event are correlated, an
event-clustered t (average within event, then t over events). Required n for a target mean:
  n ~= (z * sd / mean)^2   with z = 2 for the brief's t >= 2 bar.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass


def clv(p_close: float, d_taken: float) -> float:
    if not 0 < p_close < 1 or d_taken <= 1:
        raise ValueError("p_close in (0,1) and d_taken > 1 required")
    return p_close * d_taken - 1


def clv_pp(p_close: float, d_taken: float) -> float:
    return p_close - 1 / d_taken


def clv_log(p_close: float, d_taken: float) -> float:
    return math.log(p_close * d_taken)


@dataclass
class Summary:
    n: int
    n_events: int
    mean: float | None
    sd: float | None
    t: float | None
    t_clustered: float | None
    beat_rate: float | None
    ci95: tuple[float, float] | None
    n_needed_t2: int | None  # bets needed for t>=2 at the observed mean/sd

    def verdict(self) -> str:
        if self.n < 30 or self.mean is None:
            return f"insufficient sample (n={self.n}); no claim"
        t = self.t_clustered if self.t_clustered is not None else self.t
        if t is None:
            return f"no variance to test (n={self.n}, mean {self.mean:+.2%}); no claim"
        if t >= 2 and self.mean > 0:
            return f"positive CLV, t={t:.2f} (n={self.n}): evidence of edge"
        if t <= -2:
            return f"negative CLV, t={t:.2f} (n={self.n}): evidence of no edge"
        return f"inconclusive, t={t:.2f} (n={self.n})"


def summarize(values: list[float], events: list[str] | None = None) -> Summary:
    n = len(values)
    if n == 0:
        return Summary(0, 0, None, None, None, None, None, None, None)
    mean = statistics.fmean(values)
    beat = sum(v > 0 for v in values) / n
    if n < 2:
        return Summary(n, 1, mean, None, None, None, beat, None, None)
    sd = statistics.stdev(values)
    se = sd / math.sqrt(n)
    t = mean / se if se > 0 else None
    ci = (mean - 1.96 * se, mean + 1.96 * se)
    tc, n_ev = None, n
    if events is not None:
        by: dict[str, list[float]] = defaultdict(list)
        for v, e in zip(values, events, strict=True):
            by[e].append(v)
        n_ev = len(by)
        if n_ev >= 2:
            ev_means = [statistics.fmean(v) for v in by.values()]
            sde = statistics.stdev(ev_means)
            tc = statistics.fmean(ev_means) / (sde / math.sqrt(n_ev)) if sde > 0 else None
    need = math.ceil((2 * sd / mean) ** 2) if mean > 0 and sd > 0 else None
    return Summary(n, n_ev, mean, sd, t, tc, beat, ci, need)


def bets_needed(mean_edge: float, sd: float, t: float = 2.0) -> int:
    return math.ceil((t * sd / mean_edge) ** 2)
