"""EV bars: which edge a pick must clear to be actionable, and why one that falls short is held. Pure functions.

Rules and their rationale: docs/status/2026-12-25-profitability-upgrades.md. Every threshold is config (`[scan]`,
`[scan.sweeps.*]`, `[kalshi_pilot]` in config/lab.toml); nothing here reads the database.

Class bars (the highest that applies wins):
  core              scan.min_edge                    near-even / favourite straights
  prop_under        scan.prop_under_min_edge         prop Unders on a sharp fair: the only class below the core bar
  longshot          scan.longshot_min_edge           price above scan.longshot_decimal (+120)
  prop_over         scan.prop_over_min_edge          prop Overs
  team_total_under  scan.team_total_under_min_edge   team-total Unders
An open sweep (a time-of-day window in ET, scan.sweeps) raises the bar to its own floor.

The EV judged against the bar is the lowest of the consensus EV and the EVs with every sportsbook in the fair
de-vigged by power and by multiplicative (scan.dual_devig): an edge that exists under one de-vig method only is not
one. A pick at or above the watch floor that is not an edge carries the first reason in HOLDS that applies.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from bk_lab import odds
from bk_lab.config import KalshiPilot, Scan, Sweep
from bk_lab.fair import devig, engine
from bk_lab.ingest.base import ET

# De-vig methods logged with every flag (paper_trades.ev_mult / ev_power / ev_shin). On a two-way market Shin and
# additive give the same probabilities, so ev_shin is also the additive EV there; on a 3-way market Shin is the
# lab's own default (fair/engine.py).
DEVIG_METHODS = ("multiplicative", "power", "shin")
GATE_METHODS = ("power", "multiplicative")

# Why a pick at/above the watch floor is not an edge, in the order they are tested. The first two are about the EV
# itself; the rest are policy holds on a pick whose EV did clear its class bar (so each one's rows are exactly the
# edges that policy held back, and their CLV says what the policy cost or saved).
HOLDS = ("below_bar",        # consensus EV under the class bar (the ordinary near-edge)
         "devig_disagree",   # consensus EV clears the bar; the power or multiplicative EV does not
         "exchange_only",    # no sharp-book price behind the fair (scan.edge_requires_sharp)
         "scorer_paused",    # yes-only scorer prop while scan.enable_scorer_props is off
         "injury_news",      # prop in a game with material injury news inside scan.injury_news_guard_min
         "sweep_deferred")   # clears its class bar, not the open sweep's floor


@dataclass(frozen=True)
class Bar:
    min_edge: float
    rule: str  # core | prop_under | longshot | prop_over | team_total_under


@dataclass(frozen=True)
class Verdict:
    tier: str  # edge | watch
    bar: float  # the EV bar judged against: the class bar, raised by an open sweep
    rule: str  # the class bar's rule
    gate_ev: float  # the EV judged against the bar
    hold: str | None  # one of HOLDS when tier is watch


def is_prop(market: str) -> bool:
    return market.startswith("player_")


def is_scorer_yes(sc: Scan, market: str, selection: str) -> bool:
    """A yes-only scorer prop: the "to score" side of a scorer market (anytime touchdown / goalscorer is stored as
    over 0.5, a 2+ ladder rung as over 1.5). The under side is not a yes-only prop."""
    return market in sc.scorer_markets and selection == "over"


def class_bar(sc: Scan, market: str, selection: str, decimal: float, quality: str | None) -> Bar:
    """The EV bar for this pick's class: the core bar (or the sharp-fair prop-Under exception), raised by every
    stricter class the pick also belongs to."""
    if is_prop(market) and selection == "under" and quality == "sharp":
        bar = Bar(sc.prop_under_min_edge, "prop_under")
    else:
        bar = Bar(sc.min_edge, "core")
    stricter = []
    if decimal > sc.longshot_decimal:
        stricter.append(Bar(sc.longshot_min_edge, "longshot"))
    if is_prop(market) and selection == "over":
        stricter.append(Bar(sc.prop_over_min_edge, "prop_over"))
    if market == "team_total" and selection == "under":
        stricter.append(Bar(sc.team_total_under_min_edge, "team_total_under"))
    for b in stricter:
        if b.min_edge > bar.min_edge:
            bar = b
    return bar


def active_sweep(sc: Scan, at: dt.datetime) -> Sweep | None:
    """The sweep whose ET window contains `at`; the strictest if several overlap. None outside every window.
    `at` is converted to America/New_York wall-clock time, so the windows follow daylight saving."""
    t = at.astimezone(ET).time()
    live = [s for s in sc.sweeps
            if (s.start_et <= t < s.end_et if s.start_et <= s.end_et else t >= s.start_et or t < s.end_et)]
    return max(live, key=lambda s: s.min_edge, default=None)


def gate_ev(edge: float, evs: dict[str, float | None], dual: bool = True) -> float:
    """The EV judged against the bar: min(consensus EV, EV_power, EV_multiplicative). A method whose fair could not
    be built is left out, so with neither available (or dual off) this is the consensus EV."""
    if not dual:
        return edge
    return min([edge, *(evs[m] for m in GATE_METHODS if evs.get(m) is not None)])


def devig_evs(lines_by_method: dict[str, list[engine.FairLine]], market: str, period: str, selection: str,
              line: float | None, participant: str | None, decimal: float) -> dict[str, float | None]:
    """EV at `decimal` against the fair built with each de-vig method (engine.build_fair_lines per method); None
    where that method has no fair for the pick or a degenerate one."""
    out: dict[str, float | None] = {}
    for m in DEVIG_METHODS:
        hit = engine.fair_at(lines_by_method.get(m) or [], market, period, selection, line, participant)
        out[m] = odds.ev(hit[0], decimal) if hit and 0 < hit[0] < 1 else None
    return out


def two_way_evs(decimal_side: float | None, decimal_other: float | None, price: float) -> dict[str, float | None]:
    """EV at `price` for the first side of one sportsbook's two-way market, under each de-vig method."""
    if not (odds.is_finite_price(decimal_side) and odds.is_finite_price(decimal_other)):
        return dict.fromkeys(DEVIG_METHODS)
    return {m: odds.ev(devig.devig([decimal_side, decimal_other], m)[0], price) for m in DEVIG_METHODS}


def judge(sc: Scan, *, market: str, selection: str, decimal: float, quality: str | None, edge: float,
          evs: dict[str, float | None], sweep: Sweep | None = None, injury_news: bool = False,
          exchange_ok: bool = False) -> Verdict:
    """Edge or watch for a pick that already cleared the watch floor, with the reason when it is held.
    exchange_ok skips the exchange-only hold and no other: the Kalshi-exact pilot asks it to learn whether another
    rule (scorer pause, injury news, an open sweep) would still hold the pick."""
    cb = class_bar(sc, market, selection, decimal, quality)
    bar = max(cb.min_edge, sweep.min_edge) if sweep else cb.min_edge
    gev = gate_ev(edge, evs, sc.dual_devig)
    if edge < cb.min_edge:
        hold = "below_bar"
    elif gev < cb.min_edge:
        hold = "devig_disagree"
    elif sc.edge_requires_sharp and quality != "sharp" and not exchange_ok:
        hold = "exchange_only"
    elif not sc.enable_scorer_props and is_scorer_yes(sc, market, selection):
        hold = "scorer_paused"
    elif injury_news and is_prop(market):
        hold = "injury_news"
    elif gev < bar:
        hold = "sweep_deferred"
    else:
        hold = None
    return Verdict("watch" if hold else "edge", bar, cb.rule, gev, hold)


def pilot_tag(pc: KalshiPilot, *, league: str, market: str, basis: str, quality: str, books: list[str], ev: float,
              decimal: float) -> str | None:
    """The pilot's tag when a pick held for being exchange-only is a Kalshi-exact fair inside the pilot's scope:
    Kalshi in the pool with no sharp book, matched at the exact line (not interpolated), EV and price within the
    pilot's limits. None otherwise. The caller still checks that no other rule holds the pick (judge exchange_ok)."""
    ok = (pc.enabled and league in pc.leagues and market in pc.markets and quality == "exchange"
          and "kalshi" in books and basis == "exact" and ev >= pc.min_edge and decimal <= pc.max_decimal)
    return pc.tag if ok else None
