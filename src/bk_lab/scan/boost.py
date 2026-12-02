"""Profit-boost pricing against fair lines. ESTIMATES only.

retail boosts multiply the *profit*: boosted decimal = 1 + (d - 1)(1 + b), b = boost (0.30 = 30%).
EV per $1 = p_fair · d_boost - 1, with p_fair the fair probability of the whole bet.

Single bets: p_fair comes from the consensus fair line (or a supplied sharp price).
Parlays/SGPs: the product of leg fair probs is correct only for *independent* legs (different games).
For same-game legs we don't pretend: we report the independence price AND the break-even correlation
lift, i.e. how much the true joint probability must exceed the independent product for the boost to be +EV:
    lift_needed = (1 / d_boost) / prod(p_i) - 1
Positively correlated legs (e.g. a favourite's ML + its star's points over) raise the joint probability,
but books price SGPs with their own correlation model, so treat lift_needed as the bar we must believe we clear.
Brief evidence note: correlated SGP mispricing is weak/unclear; only consider one with a boost.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from bk_lab import odds, sizing


def boosted_decimal(decimal: float, boost: float) -> float:
    if decimal <= 1 or boost < 0:
        raise ValueError("decimal > 1 and boost >= 0 required")
    return 1 + (decimal - 1) * (1 + boost)


@dataclass
class Leg:
    description: str
    fair_prob: float  # ESTIMATE
    fair_source: str = "supplied"
    event_key: str | None = None
    book_decimal: float | None = None  # leg price at retail if known (for parlay-price sanity)


@dataclass
class BoostEval:
    book_decimal: float  # pre-boost retail price for the whole bet
    boost: float
    boosted_decimal: float
    legs: list[Leg]
    same_game: bool
    fair_prob_independent: float
    breakeven_prob: float
    ev_independent: float  # per $1, assuming independence
    lift_needed: float  # relative joint-prob lift needed to break even (0 if already +EV)
    max_stake: float | None
    stake: sizing.Stake | None
    ev_dollars: float | None
    verdict: str
    notes: list[str] = field(default_factory=list)
    label: str = "estimate"


def evaluate(book_decimal: float, boost: float, legs: list[Leg], max_stake: float | None = None,
             same_game: bool | None = None, bankroll: float = 1000.0, kelly_fraction: float = 0.25,
             floor: float = 5.0, cap: float | None = 10.0) -> BoostEval:
    if not legs:
        raise ValueError("at least one leg required")
    d_b = boosted_decimal(book_decimal, boost)
    p_ind = math.prod(leg.fair_prob for leg in legs)
    events = {leg.event_key for leg in legs if leg.event_key}
    if same_game is None:
        same_game = len(legs) > 1 and len(events) < len(legs)
    be = 1 / d_b
    ev = odds.ev(p_ind, d_b)
    lift = max(0.0, be / p_ind - 1)
    notes: list[str] = []
    legs_book = [leg.book_decimal for leg in legs]
    if len(legs) > 1 and all(legs_book):
        ind_book = math.prod(legs_book)
        notes.append(f"retail parlay price {book_decimal:.2f} vs product of retail legs {ind_book:.2f}"
                     + (" (retail prices this as correlated)" if book_decimal < ind_book * 0.98 else ""))
    cap_eff = min(x for x in (max_stake, cap) if x is not None) if (max_stake or cap) else None
    stake = None
    ev_d = None
    if len(legs) == 1 or not same_game:
        stake = sizing.size(p_ind, d_b, bankroll, kelly_fraction, floor, cap_eff)
        ev_d = round(stake.stake * ev, 2)
        if ev > 0:
            verdict = f"+EV {ev:+.1%} per $1 (fair {p_ind:.3f} vs break-even {be:.3f})"
        else:
            verdict = f"-EV {ev:+.1%}: pass"
    else:
        notes.append("same-game legs: independence price shown; correlation NOT modelled")
        if ev > 0:
            verdict = (f"+EV {ev:+.1%} assuming independence; same-game correlation unmodelled "
                       f"(negative correlation would cut this), so floor stake only")
            stake = sizing.Stake(floor, sizing.kelly_fraction(p_ind, d_b), 0.0,
                                 f"same-game: floor ${floor:g} until a correlation-aware price exists")
            ev_d = round(stake.stake * ev, 2)
        else:
            verdict = (f"needs the true joint prob to be {lift:.0%} above the independent product "
                       f"({p_ind:.4f} → {be:.4f}) to break even; judgement call, default pass")
    return BoostEval(book_decimal, boost, d_b, legs, same_game, p_ind, be, ev, lift, max_stake, stake, ev_d,
                     verdict, notes)


def to_markdown(e: BoostEval) -> str:
    head = (f"**Boost check** (estimate): retail {odds.decimal_to_american(e.book_decimal):+.0f} + {e.boost:.0%} boost → "
            f"{odds.decimal_to_american(e.boosted_decimal):+.0f} (decimal {e.boosted_decimal:.3f})")
    lines = [head]
    for leg in e.legs:
        lines.append(f"- leg: {leg.description}: fair {leg.fair_prob:.3f} ({leg.fair_source})")
    lines.append(f"- fair (independent) {e.fair_prob_independent:.4f} vs break-even {e.breakeven_prob:.4f}; "
                 f"EV {e.ev_independent:+.1%}")
    if e.stake:
        lines.append(f"- suggested stake ${e.stake.stake:g} ({e.stake.note}); EV ≈ ${e.ev_dollars:+.2f}")
    lines += [f"- note: {n}" for n in e.notes]
    lines.append(f"- **verdict: {e.verdict}**")
    return "\n".join(lines)
