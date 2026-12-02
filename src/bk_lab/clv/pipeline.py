"""CLV pipeline: capture closes at start, grade bets/paper trades vs the close, settle from final scores.

Close = consensus no-vig fair line (fair.engine) computed as of the game's start time from the latest
pre-start snapshots (max 30 min old). Quality flag per close line:
  sharp     Pinnacle in the pool
  exchange  no Pinnacle; exchange weight >= 0.5 (liquid enough by our volume proxy)
  thin      anything else (excluded from headline CLV stats, reported separately)
"""

from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict

from bk_lab.clv import core
from bk_lab.fair import engine, resolve


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def events_starting(con, lo: dt.datetime, hi: dt.datetime) -> list[tuple[str, str, dt.datetime]]:
    """(league, canonical event_key, start_time) for Pinnacle-anchored events starting in (lo, hi]."""
    return con.execute(
        """SELECT league, event_key, min(start_time) FROM odds_snapshots
           WHERE source='pinnacle' AND start_time > ? AND start_time <= ? GROUP BY 1, 2 ORDER BY 3""",
        [lo, hi]).fetchall()


def capture_closes(con, as_of: dt.datetime | None = None, lookback_h: float = 6.0) -> dict[str, int]:
    """Store closes for every anchored event that has started (within lookback) and has no close yet."""
    as_of = as_of or _now()
    done = {r[0] for r in con.execute("SELECT DISTINCT event_key FROM closes").fetchall()}
    out: dict[str, int] = {}
    leagues_resolved: set[str] = set()
    for league, key, start in events_starting(con, as_of - dt.timedelta(hours=lookback_h), as_of):
        if key in done:
            continue
        if league not in leagues_resolved:
            resolve.resolve(con, league)
            leagues_resolved.add(league)
        lines = engine.fair_lines(con, key, start, max_age_min=30, include_alternates=True)
        n = 0
        for f in lines:
            has_pin = any(b.book == "pinnacle" and b.weight > 0 for b in f.books)
            exw = sum(b.weight for b in f.books if b.book in engine.EXCHANGES)
            quality = "sharp" if has_pin else "exchange" if exw >= 0.5 else "thin"
            books = json.dumps([{"book": b.book, "weight": round(b.weight, 3),
                                 "probs": {k: round(v, 5) for k, v in b.probs.items()}} for b in f.books])
            input_ts = max(b.ts for b in f.books)
            for sel, p in f.probs.items():
                con.execute(
                    """INSERT INTO closes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
                    [key, f.market, f.period, f.participant or "", sel, f.line_for(sel), f.line_key, f.fav, p,
                     books, has_pin, exw, quality, input_ts, start, as_of])
                n += 1
        out[key] = n
    return out


def load_close_lines(con, key: str) -> list[engine.FairLine]:
    """Rebuild FairLine objects from stored closes (so engine.fair_at can interpolate)."""
    rows = con.execute("""SELECT market, period, participant, line_key, fav, selection, fair_prob, quality
                          FROM closes WHERE event_key=?""", [key]).fetchall()
    groups: dict[tuple, dict] = defaultdict(lambda: {"probs": {}, "quality": set()})
    for market, period, part, line_key, fav, sel, p, q in rows:
        g = groups[(market, period, part or None, line_key, fav)]
        g["probs"][sel] = p
        g["quality"].add(q)
    out = []
    for (market, period, part, line_key, fav), g in groups.items():
        fl = engine.FairLine(key, market, period, part, line_key, fav, g["probs"])
        fl.adjustments = sorted(g["quality"])
        out.append(fl)
    return out


_QRANK = {"sharp": 0, "exchange": 1, "thin": 2}


def grade(con, table: str = "bet_log") -> int:
    """Fill close_fair_prob/clv/clv_pp/close_quality for rows whose event has a close. Returns rows graded."""
    id_col = "bet_id" if table == "bet_log" else "trade_id"
    rows = con.execute(f"""SELECT {id_col}, event_key, market, coalesce(period,'game'), participant, selection_code,
                                  line, price_taken FROM {table}
                           WHERE event_key IS NOT NULL AND close_fair_prob IS NULL AND selection_code IS NOT NULL
                             AND price_taken > 1""").fetchall()
    cache: dict[str, list] = {}
    n = 0
    for rid, key, market, period, part, sel, line, price in rows:
        if key not in cache:
            cache[key] = load_close_lines(con, key)
        lines = cache[key]
        if not lines:
            continue
        part_n = engine._norm_player(part) if market.startswith("player_") else part
        hit = engine.fair_at(lines, market, period, sel, line, part_n)
        if not hit:
            continue
        p, how = hit
        quals = [q for f in lines if f.market == market and f.period == period for q in f.adjustments]
        quality = max(quals, key=lambda q: _QRANK.get(q, 3)) if "interpolated" in how and quals else (
            min(quals, key=lambda q: _QRANK.get(q, 3)) if quals else "thin")
        con.execute(f"""UPDATE {table} SET close_fair_prob=?, clv=?, clv_pp=?, close_quality=?, close_basis=?
                        WHERE {id_col}=?""",
                    [p, core.clv(p, price), core.clv_pp(p, price), quality, how, rid])
        n += 1
    return n


def settle_outcome(market: str, selection: str, line: float | None, home_code: str, away_code: str,
                   home_score: float, away_score: float) -> str | None:
    """win/loss/push for full-game ML/spread/total given final scores; None if not settleable here."""
    if market == "moneyline":
        if selection == "draw":
            return "win" if home_score == away_score else "loss"
        mine, theirs = ((home_score, away_score) if selection == home_code else
                        (away_score, home_score) if selection == away_code else (None, None))
        if mine is None:
            return None
        return "win" if mine > theirs else "loss" if mine < theirs else "push"
    if market == "spread" and line is not None:
        mine, theirs = ((home_score, away_score) if selection == home_code else
                        (away_score, home_score) if selection == away_code else (None, None))
        if mine is None:
            return None
        m = mine + line - theirs
        return "win" if m > 0 else "loss" if m < 0 else "push"
    if market == "total" and line is not None:
        tot = home_score + away_score
        if tot == line:
            return "push"
        return "win" if (tot > line) == (selection == "over") else "loss"
    return None


def settle(con, table: str = "paper_trades") -> int:
    """Settle pending full-game ML/spread/total rows from ESPN finals (props settle in M5 via box scores)."""
    from bk_lab.betlog import settle_pnl

    id_col = "bet_id" if table == "bet_log" else "trade_id"
    rows = con.execute(f"""
        SELECT t.{id_col}, t.market, t.selection_code, t.line, t.price_taken, t.stake,
               e.home_code, e.away_code, e.home_score, e.away_score
        FROM {table} t
        JOIN event_map m ON m.canonical_key = t.event_key
        JOIN events e ON e.event_key = m.source_key AND e.state = 'post'
        WHERE coalesce(t.result, 'pending') = 'pending' AND coalesce(t.period, 'game') = 'game'
    """).fetchall()
    n = 0
    seen = set()
    for rid, market, sel, line, price, stake, hc, ac, hs, as_ in rows:
        if rid in seen or hs is None:
            continue
        seen.add(rid)
        res = settle_outcome(market, sel, line, hc, ac, hs, as_)
        if res is None:
            continue
        pnl = settle_pnl(res, stake, price) if stake else None
        con.execute(f"UPDATE {table} SET result=?, pnl=? WHERE {id_col}=?", [res, pnl, rid])
        n += 1
    return n
