"""Stake sizing inside a fixed unit band (default $5 floor, $10 cap; set in config `[sizing]`).

Stakes stay between the floor and the cap. 1/4 Kelly on a notional bankroll (config `sizing.bankroll`, a placeholder
in the example config) is used only to RANK edges and to pick a stake WITHIN that band:
    f*    = (p·d - 1) / (d - 1)                      full-Kelly fraction
    raw   = bankroll · 1/4 · f*                       1/4-Kelly dollars
    stake = clamp(round(raw), floor, cap)             $0 if no edge
With a small bankroll, raw is usually below the floor, so most stakes are the floor. That means betting *more* than
1/4 Kelly on small edges, which is a deliberate unit choice; the note says so. Units should scale up only after
CLV over a real sample earns trust (retail books limit winning accounts). Inputs are ESTIMATES; output is a suggestion only.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Stake:
    stake: float
    kelly_full: float  # full-Kelly fraction of bankroll
    raw: float  # fractional-Kelly dollars before floor/cap
    note: str


def kelly_fraction(p: float, decimal: float) -> float:
    if not 0 < p < 1 or decimal <= 1:
        raise ValueError("p in (0,1) and decimal > 1 required")
    return (p * decimal - 1) / (decimal - 1)


def size(p: float, decimal: float, bankroll: float, fraction: float = 0.25, floor: float = 5.0,
         cap: float | None = None) -> Stake:
    f = kelly_fraction(p, decimal)
    if f <= 0:
        return Stake(0.0, f, 0.0, "no edge")
    raw = bankroll * fraction * f
    stake, note = raw, f"{fraction:g} Kelly"
    if stake < floor:
        stake, note = floor, f"floored to ${floor:g} (Kelly says ${raw:.2f})"
    if cap is not None and stake > cap:
        stake, note = cap, f"capped at ${cap:g} (Kelly says ${raw:.2f})"
    return Stake(float(round(stake)), f, raw, note)
