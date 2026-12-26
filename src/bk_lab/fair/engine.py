"""Fair-line engine: point-in-time consensus no-vig probabilities. Every output is an ESTIMATE.

Pipeline for one event at time `as_of` (no look-ahead: only rows with ts <= as_of, and no older than
`max_age` minutes before as_of, latest row per source/market/selection):
 1. Group rows into complete markets per book: moneyline (2- or 3-way), spread (same |line|, opposite
    sides), total/team_total/props (same line, over+under).
 2. Per book probabilities:
      sportsbooks -> devig(prices, method)    default "power" (2-way), "shin" (3-way): docs/research/vig-removal.md,
                                              devig-calibration.md (soccer evidence; low-moderate confidence)
      exchanges   -> normalised quote mids, only if every side has bid & ask and spread <= max_spread
 3. Consensus = weighted log-odds pool (log-linear pool for 3-way):
      logit p = sum w_b logit p_b / sum w_b
    Weights (docs/research/consensus-and-over-tax.md; judgement priors to be re-fit on our data):
      pinnacle 1.0; kalshi/polymarket 1.0 * min(1, volume / 1000); retail 0 (never in its own fair).
 4. Over-tax correction for props whose only fair source is a retail book: logit(p_over) -= delta.
Outputs carry the per-book inputs so every number is auditable.
"""

from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from dataclasses import dataclass, field

from bk_lab.fair import devig as dv
from bk_lab.fair.resolve import split_key
from bk_lab.names import norm_player

PERIOD_ORDER = {"game": 0, "1h": 1, "2h": 2, "q1": 3, "q2": 4, "q3": 5, "q4": 6, "p1": 3, "p2": 4, "p3": 5}
SPORTSBOOKS = {"pinnacle", "retail"}
EXCHANGES = {"kalshi", "polymarket"}
BASE_WEIGHTS = {"pinnacle": 1.0, "kalshi": 1.0, "polymarket": 1.0, "retail": 0.0}
EXCHANGE_VOLUME_REF = 1000.0  # $ traded/liquidity for full weight (Upside's threshold, vendor; to re-fit)
# Over-tax priors in probability points for retail props (Upside, vendor; medium evidence). Applied in logit space.
OVER_TAX_PP = {("retail", "basketball"): 0.017, ("retail", "hockey"): 0.003}


@dataclass
class BookProb:
    book: str
    probs: dict[str, float]  # selection -> fair prob (this book, after devig / mid normalisation)
    weight: float
    ts: dt.datetime
    detail: str = ""


@dataclass
class FairLine:
    event_key: str
    market: str
    period: str
    participant: str | None
    line_key: float | None  # spread: |line| (favourite in `fav`), total/props: the line
    fav: str | None  # spread favourite (selection getting -line)
    probs: dict[str, float]  # consensus fair probs (ESTIMATE)
    books: list[BookProb] = field(default_factory=list)
    method: str = "power"
    adjustments: list[str] = field(default_factory=list)
    label: str = "estimate"

    def line_for(self, selection: str) -> float | None:
        if self.market == "spread":
            if self.fav is None or self.line_key is None:
                return 0.0
            return -self.line_key if selection == self.fav else self.line_key
        return self.line_key

    @property
    def total_weight(self) -> float:
        return sum(b.weight for b in self.books)


def _logit(p: float) -> float:
    p = min(max(p, 1e-9), 1 - 1e-9)
    return math.log(p / (1 - p))


def _sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def pool(books: list[BookProb]) -> dict[str, float]:
    """Weighted log-odds pool (2-way) / log-linear pool (n-way). Books with weight 0 are ignored."""
    books = [b for b in books if b.weight > 0]
    if not books:
        return {}
    sels = sorted(set.intersection(*(set(b.probs) for b in books)))
    if not sels:
        return {}
    W = sum(b.weight for b in books)
    if len(sels) == 2:
        a, c = sels
        la = sum(b.weight * _logit(b.probs[a] / (b.probs[a] + b.probs[c])) for b in books) / W
        pa = _sigmoid(la)
        return {a: pa, c: 1 - pa}
    logs = {s: sum(b.weight * math.log(max(b.probs[s], 1e-12)) for b in books) / W for s in sels}
    z = sum(math.exp(v) for v in logs.values())
    return {s: math.exp(v) / z for s, v in logs.items()}


def over_tax(p_over: float, delta_pp: float) -> float:
    """Shift a no-vig over probability down by ~delta_pp (applied in logit space at p≈0.5)."""
    if delta_pp <= 0:
        return p_over
    d = _logit(0.5 + delta_pp / 2) - _logit(0.5 - delta_pp / 2)  # logit shift equivalent to delta at 50%
    return _sigmoid(_logit(p_over) - d)


def _group_key(r: dict, teams_: tuple[str, str]) -> tuple | None:
    m = r["market"]
    if m == "moneyline":
        return (m, r["period"], None, None, None)
    if m == "spread":
        if r["line"] is None:
            return None
        a, b = teams_
        other = b if r["selection"] == a else a if r["selection"] == b else None
        if other is None:
            return None
        fav = None if r["line"] == 0 else (r["selection"] if r["line"] < 0 else other)
        return (m, r["period"], None, abs(r["line"]), fav)
    if r["line"] is None:
        return None
    return (m, r["period"], r["participant"], r["line"], None)


def _norm_player(name: str | None) -> str | None:
    return norm_player(name)


def latest_rows(con, keys: list[str], as_of: dt.datetime, max_age_min: float) -> list[dict]:
    """Latest row per (source, book, market, period, participant, line, selection) in the window."""
    lo = as_of - dt.timedelta(minutes=max_age_min)
    ph = ",".join("?" * len(keys))
    q = f"""SELECT * FROM (
              SELECT *, row_number() OVER (PARTITION BY source, book, market, period, participant, line, selection,
                                           price_kind ORDER BY ts DESC) rn
              FROM odds_snapshots
              WHERE event_key IN ({ph}) AND ts <= ? AND ts >= ? AND price_kind IN ('live', 'current'))
            WHERE rn = 1"""
    cur = con.execute(q, [*keys, as_of, lo])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]


def _book_prob(book: str, rows: list[dict], method: str, max_spread: float, n_needed: int) -> BookProb | None:
    by_sel: dict[str, dict] = {}
    for r in rows:
        by_sel[r["selection"]] = r
    if len(by_sel) != n_needed:
        return None
    ts = max(r["ts"] for r in by_sel.values())
    sels = sorted(by_sel)
    if book in EXCHANGES:
        mids, spreads, vols = [], [], []
        for s in sels:
            r = by_sel[s]
            if r["prob_bid"] is None or r["prob_ask"] is None:
                return None
            mids.append((r["prob_bid"] + r["prob_ask"]) / 2)
            spreads.append(r["prob_ask"] - r["prob_bid"])
            vols.append(r["volume"] or 0.0)
        if max(spreads) > max_spread or sum(mids) <= 0:
            return None
        tot = sum(mids)
        w = BASE_WEIGHTS[book] * min(1.0, max(vols) / EXCHANGE_VOLUME_REF)
        return BookProb(book, {s: m / tot for s, m in zip(sels, mids, strict=True)}, w, ts,
                        f"mid; max spread {max(spreads):.3f}; vol {max(vols):.0f}")
    prices = [by_sel[s]["price_decimal"] for s in sels]
    if any(p is None or p <= 1 for p in prices):
        return None
    probs = dv.devig(prices, method)
    margin = sum(1 / p for p in prices) - 1
    return BookProb(book, dict(zip(sels, probs, strict=True)), BASE_WEIGHTS.get(book, 0.15), ts,
                    f"{method}; margin {margin:.2%}")


def fair_lines(con, event_key: str, as_of: dt.datetime | None = None, *, method: str = "power",
               method_3way: str = "shin",
               max_age_min: float = 30.0, max_spread: float = 0.06, include_alternates: bool = False,
               apply_over_tax: bool = True) -> list[FairLine]:
    """All fair lines for an event (canonical or source key) as of `as_of` (default: now)."""
    rows = event_rows(con, event_key, as_of, max_age_min=max_age_min, include_alternates=include_alternates)
    return build_fair_lines(rows, event_key, method=method, method_3way=method_3way, max_spread=max_spread,
                            apply_over_tax=apply_over_tax)


def event_rows(con, event_key: str, as_of: dt.datetime | None = None, *, max_age_min: float = 30.0,
               include_alternates: bool = False) -> list[dict]:
    """The point-in-time rows fair lines are built from. Fetch once, then build_fair_lines per de-vig method."""
    as_of = as_of or dt.datetime.now(dt.UTC)
    return [r for r in latest_rows(con, _keys(con, event_key), as_of, max_age_min)
            if include_alternates or not r["is_alternate"]]


def build_fair_lines(rows: list[dict], event_key: str, *, method: str = "power", method_3way: str = "shin",
                     max_spread: float = 0.06, apply_over_tax: bool = True) -> list[FairLine]:
    """Fair lines from rows already fetched (event_rows). `method` de-vigs 2-way sportsbook markets, `method_3way`
    3-way ones; exchange mids are not de-vigged, so they are the same under every method."""
    if not rows:
        return []
    _, _, ta, tb = split_key(event_key)
    sport = rows[0]["sport"]
    groups: dict[tuple, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        r = dict(r)
        r["participant"] = _norm_player(r["participant"]) if r["market"].startswith("player_") else r["participant"]
        g = _group_key(r, (ta, tb))
        if g is not None:
            groups[g][r["book"]].append(r)
    out: list[FairLine] = []
    for (market, period, participant, line_key, fav), by_book in groups.items():
        n_needed = 2
        if market == "moneyline" and any(r["selection"] == "draw" for rs in by_book.values() for r in rs):
            n_needed = 3
        m = method_3way if n_needed == 3 else method  # docs/research/devig-calibration.md
        books = [b for bk, rs in by_book.items() if (b := _book_prob(bk, rs, m, max_spread, n_needed))]
        if not books:
            continue
        probs = pool(books)
        adjustments: list[str] = []
        if not probs:
            # no sharp source: fall back to retail no-vig (weight-0 books) and say so
            retail = [BookProb(b.book, b.probs, 1.0, b.ts, b.detail) for b in books]
            probs = pool(retail)
            adjustments.append("retail-only fair (no sharp source): low confidence")
            if apply_over_tax and market.startswith("player_") and "over" in probs:
                delta = max(OVER_TAX_PP.get((b.book, sport), 0.0) for b in books)
                if delta:
                    po = over_tax(probs["over"], delta)
                    probs = {"over": po, "under": 1 - po}
                    adjustments.append(f"over-tax {delta * 100:.1f}pp (vendor prior)")
        if probs:
            out.append(FairLine(event_key, market, period, participant, line_key, fav, probs, books, m,
                                adjustments))
    out.sort(key=lambda f: (PERIOD_ORDER.get(f.period, 99), f.market, f.participant or "", f.line_key or 0))
    return out


def _keys(con, event_key: str) -> list[str]:
    aliases = con.execute("SELECT source_key FROM event_map WHERE canonical_key = ?", [event_key]).fetchall()
    return [event_key] + [a[0] for a in aliases if a[0] != event_key]


def book_prices(con, event_key: str, as_of: dt.datetime | None = None, max_age_min: float = 60.0) -> dict:
    """Latest retail-book prices we hold: {(market, period, participant, selection, line): decimal}."""
    as_of = as_of or dt.datetime.now(dt.UTC)
    out = {}
    for r in latest_rows(con, _keys(con, event_key), as_of, max_age_min):
        if r["book"] == "retail" and r["price_decimal"]:
            out[(r["market"], r["period"], r["participant"], r["selection"], r["line"])] = r["price_decimal"]
    return out


def fair_at(lines: list[FairLine], market: str, period: str, selection: str, line: float | None,
            participant: str | None = None, max_gap: float = 3.0) -> tuple[float, str] | None:
    """Fair prob for `selection` at `line`: exact match, else logit-linear interpolation between the nearest
    fair lines on either side (within 2*max_gap points). Returns (prob, how) or None. ESTIMATE."""
    hit = fair_at_ex(lines, market, period, selection, line, participant, max_gap)
    return (hit[0], hit[1]) if hit else None


def quality_of(used: list[FairLine]) -> str:
    """sharp: every line used had Pinnacle in the pool; exchange: liquid exchange weight >= 0.5; else thin."""
    def q(f: FairLine) -> str:
        if any(b.book == "pinnacle" and b.weight > 0 for b in f.books):
            return "sharp"
        if sum(b.weight for b in f.books if b.book in EXCHANGES) >= 0.5:
            return "exchange"
        return "thin"
    order = {"sharp": 0, "exchange": 1, "thin": 2}
    return max((q(f) for f in used), key=order.get, default="thin")


def fair_at_ex(lines: list[FairLine], market: str, period: str, selection: str, line: float | None,
               participant: str | None = None, max_gap: float = 3.0) -> tuple[float, str, list[FairLine]] | None:
    pts: list[tuple[float, float, FairLine]] = []
    for f in lines:
        if f.market != market or f.period != period or (participant and f.participant != participant):
            continue
        if selection not in f.probs:
            continue
        ln = f.line_for(selection)
        if ln is None and line is None:
            return f.probs[selection], "exact", [f]
        if ln is None or line is None:
            continue
        pts.append((ln, f.probs[selection], f))
    exact = [(p, f) for ln, p, f in pts if math.isclose(ln, line)]
    if exact:
        return exact[0][0], "exact", [exact[0][1]]
    below = max((x for x in pts if x[0] < line), default=None, key=lambda x: x[0])
    above = min((x for x in pts if x[0] > line), default=None, key=lambda x: x[0])
    if below and above and above[0] - below[0] <= 2 * max_gap:
        t = (line - below[0]) / (above[0] - below[0])
        lg = _logit(below[1]) + t * (_logit(above[1]) - _logit(below[1]))
        return _sigmoid(lg), f"interpolated {below[0]:g}..{above[0]:g}", [below[2], above[2]]
    return None
