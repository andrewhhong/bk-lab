"""Human/JSON views of fair lines for one event, including retail price vs fair (edge = EV per $1, ESTIMATE)."""

from __future__ import annotations

import datetime as dt

from bk_lab import odds
from bk_lab.fair import engine, resolve


def find_events(con, query: str, league: str | None = None, as_of: dt.datetime | None = None) -> list[str]:
    """Canonical event keys matching `query` (an exact key, or team code/name fragments) from as_of onward."""
    as_of = as_of or dt.datetime.now(dt.UTC)
    if query.count(":") == 2:
        return [query]
    leagues = [league] if league else [r[0] for r in con.execute(
        "SELECT DISTINCT league FROM odds_snapshots WHERE source='pinnacle'").fetchall()]
    for lg in leagues:
        resolve.resolve(con, lg)
    q = query.lower().replace(" ", "-")
    rows = con.execute(
        """SELECT DISTINCT event_key FROM odds_snapshots
           WHERE source='pinnacle' AND (? IS NULL OR league=?) AND start_time > ? AND ts > ? - INTERVAL 1 DAY""",
        [league, league, as_of, as_of]).fetchall()
    keys = [r[0] for r in rows]
    parts = [p for p in q.split("~") if p]
    return sorted(k for k in keys if all(p in k.lower() for p in parts))


def event_view(con, key: str, as_of: dt.datetime | None = None, props: bool = False) -> dict:
    as_of = as_of or dt.datetime.now(dt.UTC)
    fl = engine.fair_lines(con, key, as_of)
    bk = engine.book_prices(con, key, as_of)
    lines = []
    for f in fl:
        if f.market.startswith("player_") and not props:
            continue
        has_sharp = any(b.book == "pinnacle" for b in f.books)
        if not has_sharp and f.market != "moneyline" and not f.market.startswith("player_"):
            continue  # exchange-only ladder rungs: used for interpolation, not listed
        lines.append({
            "market": f.market, "period": f.period, "participant": f.participant,
            "selections": {s: {"line": f.line_for(s), "fair_prob": round(p, 4),
                               "fair_american": round(odds.decimal_to_american(1 / p)) if 0 < p < 1 else None}
                           for s, p in f.probs.items()},
            "books": [{"book": b.book, "weight": round(b.weight, 2), "probs": {k: round(v, 4) for k, v in b.probs.items()},
                       "detail": b.detail} for b in f.books],
            "adjustments": f.adjustments, "label": "estimate",
        })
    book_rows = []
    for (market, period, participant, sel, line), dec in sorted(bk.items(), key=str):
        hit = engine.fair_at(fl, market, period, sel, line, participant)
        if not hit:
            continue
        p, how = hit
        book_rows.append({"market": market, "period": period, "selection": sel, "line": line,
                        "book_american": round(odds.decimal_to_american(dec)), "fair_prob": round(p, 4),
                        "edge": round(odds.ev(p, dec), 4), "fair_basis": how, "label": "estimate"})
    return {"event_key": key, "as_of": as_of.isoformat(), "fair": lines, "retail_vs_fair": book_rows}
