"""Historical backtest of the X news signal (research only).

1. candidates(): news events this season from box scores: the first game of each absence streak ("out") and the
   first game back after >= 2 missed games ("return") for regulars (>= 28 mpg, >= 5 games).
2. rank_by_kalshi(): size of each event's pre-game market move. The team's Kalshi game price is read at 10:00 ET
   (or the previous evening for "out" news, which often lands at the 5 p.m. day-before report) and just before tip,
   from hourly candles. The biggest movers are the events worth requesting historical posts for.
3. run(): for historical posts the operator drops in data/x_inbox/backfill/ (same JSONL format):
     - lead vs the OFFICIAL report from archived NBA injury PDFs (15-min since 2025-12-22): the status in the last
       report at or before the post, and the first later report showing the posted status;
     - Kalshi reaction from 1-minute candles: the game market for the player's team and, per affected player
       (the player + top teammates), the prop ladder closest to 50% at the post. Move = first minute where the
       bid/ask mid moved >= 2 cents (probability points) from the pre-post mid. Lead is bracketed by the candle
       minute: [lead_hi - 1, lead_hi].
   This measures the SHARP/exchange reaction, not retail's (no retail history exists; retail lag is forward-only).
"""

from __future__ import annotations

import datetime as dt
import statistics
from dataclasses import dataclass

from bk_lab.ingest import nba_injuries as ni
from bk_lab.ingest.base import ET
from bk_lab.ingest.kalshi_history import PROP_SERIES, KalshiHistory
from bk_lab.models import x_signal as xs
from bk_lab.names import norm_player

MOVE_MIN = 0.02  # 2 cents on Kalshi = 2 probability points
CADENCE_CHANGE = dt.datetime(2025, 12, 22, tzinfo=ET)  # official reports hourly before, 15-min after

DDL = """
CREATE TABLE IF NOT EXISTS x_backtest_events (
    mention_id VARCHAR, post_id VARCHAR, posted_at TIMESTAMPTZ, player VARCHAR, status VARCHAR, role VARCHAR,
    target VARCHAR, ticker VARCHAR, series VARCHAR, baseline_mid DOUBLE, move_ts TIMESTAMPTZ, lead_min_lo DOUBLE,
    lead_min_hi DOUBLE, cents DOUBLE, mid_at_tip DOUBLE, move_to_tip_cents DOUBLE, tip TIMESTAMPTZ,
    PRIMARY KEY (mention_id, ticker));
CREATE TABLE IF NOT EXISTS x_backtest_official (
    mention_id VARCHAR PRIMARY KEY, prior_status VARCHAR, prior_report_ts TIMESTAMPTZ, first_listing_ts TIMESTAMPTZ,
    lead_vs_official_min DOUBLE, reports_checked INTEGER, already_known BOOLEAN, source_file VARCHAR,
    team_code VARCHAR, game_date DATE, tip TIMESTAMPTZ, status VARCHAR);
"""


# ---------------------------------------------------------------- 1. candidate news events

@dataclass
class NewsEvent:
    player: str
    team: str
    opp: str
    kind: str  # out | return
    game_id: str
    game_date: dt.date
    tip: dt.datetime | None
    mpg: float
    ppg: float
    missed: int  # length of the absence streak (out) or games missed before returning (return)
    kalshi_move_cents: float | None = None
    kalshi_from: float | None = None
    kalshi_to: float | None = None


def candidates(con, min_mpg: float = 28.0, min_played: int = 5) -> list[NewsEvent]:
    regs = con.execute("""SELECT team_code, player, avg(min), avg(pts), min(game_date) FROM player_games
                          WHERE min > 0 AND NOT dnp GROUP BY 1, 2 HAVING avg(min) >= ? AND count(*) >= ?""",
                       [min_mpg, min_played]).fetchall()
    out = []
    for team, player, mpg, ppg, first in regs:
        games = con.execute("""SELECT game_id, game_date, min(start_time), any_value(opp_code) FROM player_games
                               WHERE team_code = ? AND game_date >= ? GROUP BY 1, 2 ORDER BY 2""",
                            [team, first]).fetchall()
        played = {r[0] for r in con.execute("""SELECT game_id FROM player_games WHERE team_code=? AND player=?
                                               AND min > 0 AND NOT dnp""", [team, player]).fetchall()}
        streak = 0
        for gid, gd, tip, opp in games:
            if gid in played:
                if streak >= 2:
                    out.append(NewsEvent(player, team, opp, "return", gid, gd, tip, mpg, ppg, streak))
                streak = 0
            else:
                if streak == 0:
                    out.append(NewsEvent(player, team, opp, "out", gid, gd, tip, mpg, ppg, 1))
                streak += 1
                if out and out[-1].kind == "out" and out[-1].player == player:
                    out[-1].missed = streak
    return out


def rank_by_kalshi(events: list[NewsEvent], kh: KalshiHistory | None = None) -> list[NewsEvent]:
    """Fill each event's pre-game Kalshi move for the player's team; sort by |move| (largest first)."""
    kh = kh or KalshiHistory()
    for e in events:
        if e.tip is None:
            continue
        et = kh.game_event_ticker(e.game_date, e.team, e.opp)
        if not et:
            continue
        ev = kh.event(et) or {}
        mk = next((m for m in ev.get("markets", []) if (_team_of(m) or "").upper() == e.team.upper()), None)
        if not mk:
            continue
        start = dt.datetime.combine(e.game_date - dt.timedelta(days=1), dt.time(17), ET) if e.kind == "out" else \
            dt.datetime.combine(e.game_date, dt.time(10), ET)
        cs = [c for c in kh.candles("KXNBAGAME", mk["ticker"], start, e.tip, 60) if c.mid is not None]
        if len(cs) >= 2:
            e.kalshi_from, e.kalshi_to = cs[0].mid, cs[-1].mid
            e.kalshi_move_cents = round((cs[-1].mid - cs[0].mid) * 100, 1)
    return sorted(events, key=lambda e: -abs(e.kalshi_move_cents or 0))


def _team_of(market: dict) -> str | None:
    from bk_lab import teams

    code = market["ticker"].rsplit("-", 1)[-1]
    return teams.canon("nba", code) if teams.is_known("nba", code) else teams.canon(
        "nba", market.get("yes_sub_title") or code)


# ---------------------------------------------------------------- 3. backtest run on backfill posts

def _slots(lo: dt.datetime, hi: dt.datetime, step: int | None = None) -> list[dt.datetime]:
    """Report slots in [lo, hi] (ET): 15-min since 2025-12-22, hourly before (or a forced step)."""
    step = step or (15 if lo >= CADENCE_CHANGE else 60)
    t = lo.astimezone(ET).replace(second=0, microsecond=0)
    t = t.replace(minute=t.minute - t.minute % step)
    if t < lo:
        t += dt.timedelta(minutes=step)
    out = []
    while t <= hi:
        out.append(t)
        t += dt.timedelta(minutes=step)
    return out


def _report_url(slot: dt.datetime) -> str:
    if slot < CADENCE_CHANGE:  # hourly names before 2025-12-22: Injury-Report_YYYY-MM-DD_hhPM.pdf
        h12 = slot.hour % 12 or 12
        return (f"https://ak-static.cms.nba.com/referee/injury/Injury-Report_{slot.date().isoformat()}_"
                f"{h12:02d}{'AM' if slot.hour < 12 else 'PM'}.pdf")
    return ni.report_url(slot)


_MISSING: set[str] = set()  # report URLs that returned 403/404 this run (not yet published / never published)


def official_timeline(con, post_ts: dt.datetime, before_min: int = 24 * 60, after_min: int = 240, get=None,
                      cache_dir=None, sleep=None, tail_min: int = 14 * 60) -> int:
    """Fetch (cached) archived official PDFs around a post into injury_reports (no change diffing):
    hourly slots for the look-back (enough to tell whether the news was already on the report), 15-min slots
    from the post to +after_min (lead resolution), then hourly to +tail_min (late listings, e.g. a West Coast
    team's day-before report). Polite: ~1 request/s, 403s remembered for the run."""
    import time

    import httpx

    from bk_lab import config
    from bk_lab.ingest.http import USER_AGENT

    con.execute(ni.DDL)
    cache_dir = cache_dir or config.load().db_path.parent / "cache" / "injury"
    cache_dir.mkdir(parents=True, exist_ok=True)
    get = get or (lambda url: httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=30))
    sleep = sleep if sleep is not None else time.sleep
    slots = sorted(set(_slots(post_ts - dt.timedelta(minutes=before_min), post_ts, 60)
                       + _slots(post_ts - dt.timedelta(minutes=15), post_ts + dt.timedelta(minutes=after_min))
                       + _slots(post_ts + dt.timedelta(minutes=after_min), post_ts + dt.timedelta(minutes=tail_min), 60)))
    n = 0
    for slot in slots:
        if con.execute("SELECT 1 FROM injury_reports WHERE report_ts = ? LIMIT 1", [slot]).fetchone():
            continue
        url = _report_url(slot)
        f = cache_dir / url.rsplit("/", 1)[-1]
        if url in _MISSING:
            continue
        if f.exists():
            data = f.read_bytes()
        else:
            r = get(url)
            sleep(1.0)
            if r.status_code in (403, 404):
                _MISSING.add(url)
                continue
            r.raise_for_status()
            data = r.content
            f.write_bytes(data)
        ts, rows = ni.parse_pdf(data)
        for row in rows:
            con.execute("INSERT INTO injury_reports VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                        [ts or slot, row.game_date, row.game_time, row.matchup, row.team, row.team_code, row.player,
                         row.status, row.reason, dt.datetime.now(dt.UTC)])
        n += 1
    return n


def official_lead(con, player: str, team: str, status: str, post_ts: dt.datetime) -> tuple:
    """(prior_status, prior_ts, listing_ts, lead_min, reports_after, already_known).

    lead_min > 0: the first report showing the posted status came AFTER the post (X led by that many minutes).
    lead_min < 0: the report already showed it (already_known); lead = start of that continuous listing - post."""
    key = norm_player(player)
    reps = con.execute("""SELECT report_ts, player, status FROM injury_reports WHERE team_code = ?
                          AND report_ts BETWEEN ? AND ? ORDER BY report_ts""",
                       [team, post_ts - dt.timedelta(hours=30), post_ts + dt.timedelta(hours=15)]).fetchall()
    times = sorted({r[0] for r in reps})
    by_ts: dict = {}
    for ts, p, st in reps:
        if norm_player(p) == key:
            by_ts[ts] = st

    def consistent(st):
        m = xs.OFFICIAL_MAP.get(st)
        return m == status or (status in xs.OUT_LIKE and m in xs.OUT_LIKE)

    before = [t for t in times if t <= post_ts]
    after = [t for t in times if t > post_ts]
    prior_ts = before[-1] if before else None
    prior = by_ts.get(prior_ts) if prior_ts else None
    if status == "available":
        prior_ok = prior_ts is not None and (prior is None or consistent(prior))
        was_listed = any(t in by_ts and not consistent(by_ts[t]) for t in before)
        if prior_ok and was_listed:  # already off the report / upgraded before the post
            start = next(t for t in reversed(before) if t in by_ts and not consistent(by_ts[t]))
            nxt = before[before.index(start) + 1]
            return prior, prior_ts, nxt, (nxt - post_ts).total_seconds() / 60, len(after), True
        first = next((t for t in after if by_ts.get(t) is None or consistent(by_ts.get(t))), None)
    else:
        if prior is not None and consistent(prior):
            start = prior_ts
            for t in reversed(before):
                if t in by_ts and consistent(by_ts[t]):
                    start = t
                else:
                    break
            return prior, prior_ts, start, (start - post_ts).total_seconds() / 60, len(after), True
        first = next((t for t in after if consistent(by_ts.get(t))), None)
    lead = (first - post_ts).total_seconds() / 60 if first else None
    return prior, prior_ts, first, lead, len(after), False


def _window(kh: KalshiHistory, series: str, ticker: str, game_date: dt.date, tip: dt.datetime):
    """All 1-min candles for a market from 17:00 ET the day before to tip: ONE request per market, sliced locally."""
    start = dt.datetime.combine(game_date - dt.timedelta(days=1), dt.time(17), ET)
    return [c for c in kh.candles(series, ticker, start, tip, 1) if c.mid is not None]


def kalshi_reaction(kh: KalshiHistory, ticker: str, series: str, post_ts: dt.datetime, tip: dt.datetime | None,
                    horizon_min: int = 120, game_date: dt.date | None = None) -> dict | None:
    end = min(post_ts + dt.timedelta(minutes=horizon_min), tip) if tip else post_ts + dt.timedelta(minutes=horizon_min)
    if end <= post_ts:
        return None
    if game_date and tip:
        cs = [c for c in _window(kh, series, ticker, game_date, tip) if post_ts - dt.timedelta(minutes=30) < c.ts <= end]
    else:
        cs = [c for c in kh.candles(series, ticker, post_ts - dt.timedelta(minutes=30), end, 1) if c.mid is not None]
    before = [c for c in cs if c.ts <= post_ts]
    after = [c for c in cs if c.ts > post_ts]
    if not before or not after:
        return None
    base = before[-1].mid
    mv = next((c for c in after if abs(c.mid - base) >= MOVE_MIN), None)
    out = {"baseline_mid": base, "mid_at_tip": after[-1].mid, "move_to_tip_cents": round((after[-1].mid - base) * 100, 1)}
    if mv:
        hi = (mv.ts - post_ts).total_seconds() / 60
        out |= {"move_ts": mv.ts, "lead_min_lo": max(0.0, hi - 1), "lead_min_hi": hi,
                "cents": round((mv.mid - base) * 100, 1)}
    return out


def _prop_ticker(kh: KalshiHistory, game_event: str, series: str, player: str, post_ts: dt.datetime,
                 game_date: dt.date | None = None, tip: dt.datetime | None = None) -> str | None:
    """The player's ladder rung closest to 50% just before the post (most informative)."""
    ev = kh.event(game_event.replace("KXNBAGAME", series)) or {}
    key = norm_player(player)
    rungs = [m for m in ev.get("markets", []) if norm_player((m.get("title") or "").split(":")[0]) == key]
    best, best_d = None, 9.0
    for m in rungs:
        if game_date and tip:
            cs = [c for c in _window(kh, series, m["ticker"], game_date, tip) if c.ts <= post_ts]
        else:
            cs = [c for c in kh.candles(series, m["ticker"], post_ts - dt.timedelta(minutes=30), post_ts, 1)
                  if c.mid is not None]
        if cs and abs(cs[-1].mid - 0.5) < best_d:
            best, best_d = m["ticker"], abs(cs[-1].mid - 0.5)
    return best


def run(con, kh: KalshiHistory | None = None, get_pdf=None, teammates: int = 3, sleep=None) -> dict:
    """Backtest every credible backfill mention: official lead + Kalshi reaction. Returns counts."""
    from bk_lab.models.redistribution import redistribute

    kh = kh or KalshiHistory()
    con.execute(DDL)
    # fresh run: drop earlier mentions/results for backfill posts (parsing may have changed)
    old = "SELECT mention_id FROM x_mentions m JOIN x_posts p ON p.id = m.post_id WHERE p.source_file LIKE 'backfill/%'"
    con.execute(f"DELETE FROM x_backtest_events WHERE mention_id IN ({old})")
    con.execute(f"DELETE FROM x_backtest_official WHERE mention_id IN ({old})")
    con.execute(f"DELETE FROM x_mentions WHERE mention_id IN ({old})")
    xs.parse_posts(con)
    rows = con.execute("""SELECT m.mention_id, m.post_id, p.posted_at, m.player, m.team_code, m.status, p.source_file
                          FROM x_mentions m JOIN x_posts p ON p.id = m.post_id
                          WHERE p.credible AND p.source_file LIKE 'backfill/%' ORDER BY p.posted_at""").fetchall()
    n_off = n_k = 0
    for mid, pid, posted, player, team, status, src in rows:
        g = con.execute("""SELECT game_date, min(start_time), any_value(opp_code) FROM player_games
                           WHERE team_code = ? AND start_time > ? GROUP BY 1 ORDER BY 2 LIMIT 1""",
                        [team, posted - dt.timedelta(minutes=5)]).fetchone()
        gd, tip, opp = g if g else (None, None, None)
        if status != "starting":
            official_timeline(con, posted, get=get_pdf, sleep=sleep)
            prior, prior_ts, first, lead, checked, known = official_lead(con, player, team, status, posted)
        else:
            prior = prior_ts = first = lead = None
            checked, known = 0, False
        con.execute("INSERT OR REPLACE INTO x_backtest_official VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    [mid, prior, prior_ts, first, lead, checked, known, src, team, gd, tip, status])
        n_off += 1
        if not g:
            continue
        et = kh.game_event_ticker(gd, team, opp)
        if not et:
            continue
        targets: list[tuple[str, str, str, str]] = []  # (role, target, series, ticker)
        ev = kh.event(et) or {}
        gm = next((m for m in ev.get("markets", []) if (_team_of(m) or "").upper() == team.upper()), None)
        if gm:
            targets.append(("game", team, "KXNBAGAME", gm["ticker"]))
        people = [(player, "player")]
        if status in xs.OUT_LIKE or status == "available":
            try:
                mates = redistribute(con, team, player, gd, "out" if status in xs.OUT_LIKE else "return")
            except Exception:  # noqa: BLE001 - no box scores for that window
                mates = []
            people += [(p.player, "teammate") for p in mates[:teammates]]
        for who, role in people:
            t = _prop_ticker(kh, et, PROP_SERIES["player_points"], who, posted, gd, tip)
            if t:
                targets.append((role, who, PROP_SERIES["player_points"], t))
        for role, target, series, ticker in targets:
            r = kalshi_reaction(kh, ticker, series, posted, tip, game_date=gd)
            if r is None:
                continue
            con.execute("INSERT OR REPLACE INTO x_backtest_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        [mid, pid, posted, player, status, role, target, ticker, series, r["baseline_mid"],
                         r.get("move_ts"), r.get("lead_min_lo"), r.get("lead_min_hi"), r.get("cents"),
                         r["mid_at_tip"], r["move_to_tip_cents"], tip])
            n_k += 1
    return {"mentions": len(rows), "official_rows": n_off, "kalshi_rows": n_k}


def summarize(con) -> dict:
    con.execute(DDL)
    off = con.execute("""SELECT lead_vs_official_min, already_known FROM x_backtest_official
                         WHERE lead_vs_official_min IS NOT NULL""").fetchall()
    leads = [r[0] for r in off]
    never = con.execute("""SELECT count(*) FROM x_backtest_official WHERE lead_vs_official_min IS NULL
                           AND status <> 'starting'""").fetchone()[0]
    out = {"vs_official": {"n": len(leads), "median_lead_min": statistics.median(leads) if leads else None,
                           "share_x_first": (sum(x > 0 for x in leads) / len(leads)) if leads else None,
                           "already_known": sum(1 for r in off if r[1]), "no_official_listing": never}}
    for role in ("game", "player", "teammate"):
        rs = con.execute("""SELECT lead_min_hi, cents, move_to_tip_cents FROM x_backtest_events WHERE role = ?""",
                         [role]).fetchall()
        moved = [r for r in rs if r[0] is not None]
        out[f"kalshi_{role}"] = {
            "markets": len(rs), "moved_2c": len(moved),
            "median_lead_hi_min": statistics.median(r[0] for r in moved) if moved else None,
            "median_first_move_cents": statistics.median(abs(r[1]) for r in moved) if moved else None,
            "share_unmoved_at_5min": (sum(1 for r in rs if r[0] is None or r[0] > 5) / len(rs)) if rs else None,
            "median_move_to_tip_cents": statistics.median(abs(r[2]) for r in rs) if rs else None}
    return out


# ---------------------------------------------------------------- request list for the operator

def requests(ranked: list[NewsEvent], sources: dict[str, xs.Source], top_games: int = 20) -> list[dict]:
    """Group ranked events by game (both sides' news) and build one X search query per team involved."""
    games: dict[tuple, dict] = {}
    for e in ranked:
        if e.kalshi_move_cents is None:
            continue
        k = (e.game_date, tuple(sorted((e.team, e.opp))))
        g = games.setdefault(k, {"game_date": e.game_date, "tip": e.tip, "teams": {}, "move": e.kalshi_move_cents,
                                 "kalshi_team": e.team, "from": e.kalshi_from, "to": e.kalshi_to})
        g["teams"].setdefault(e.team, []).append(e)
    ranked_games = sorted(games.values(), key=lambda g: -abs(g["move"]))[:top_games]
    out = []
    for i, g in enumerate(ranked_games, 1):
        qs = []
        start = dt.datetime.combine(g["game_date"] - dt.timedelta(days=1), dt.time(17), ET)
        end = (g["tip"] + dt.timedelta(minutes=15)) if g["tip"] else \
            dt.datetime.combine(g["game_date"], dt.time(23, 59), ET)
        for team, evs in sorted(g["teams"].items()):
            names = sorted({e.player.split()[-1] for e in evs})
            handles = xs.poll_handles(sources, [team])
            name_q = " OR ".join(f'"{n}"' for n in names)
            qs.append({"team": team, "players": [f"{e.player} ({e.kind}, {e.ppg:.1f} ppg)" for e in evs],
                       "query": f'({name_q}) ({" OR ".join("from:" + h for h in handles)}) -is:retweet',
                       "start_time": start.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "end_time": end.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")})
        out.append({"rank": i, "game_date": g["game_date"].isoformat(),
                    "tip_et": g["tip"].astimezone(ET).strftime("%H:%M") if g["tip"] else "",
                    "kalshi": f"{g['kalshi_team']} {g['from']:.2f}->{g['to']:.2f} ({g['move']:+.1f}c)",
                    "queries": qs})
    return out


def requests_markdown(reqs: list[dict]) -> str:
    header = ("| # | game date | tip (ET) | Kalshi pre-game move | team | news players | start_time (UTC) | "
              "end_time (UTC) | query |")
    lines = [header, "|---|---|---|---|---|---|---|---|---|"]
    for r in reqs:
        for j, q in enumerate(r["queries"]):
            head = (f"| {r['rank']} | {r['game_date']} | {r['tip_et']} | {r['kalshi']} |" if j == 0
                    else "| | | | |")
            lines.append(f"{head} {q['team']} | {'; '.join(q['players'])} | {q['start_time']} | {q['end_time']} | "
                         f"`{q['query']}` |")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- per-game report

def _med(xs_):
    xs_ = [x for x in xs_ if x is not None]
    return statistics.median(xs_) if xs_ else None


def per_game(con) -> list[dict]:
    """Per backfill game (file prefix NN-TEAM): posts, mentions, lead vs official and Kalshi reaction, for all
    mentions and for the EARLIEST post per (player, status), which is the one that could carry an edge."""
    con.execute(DDL)
    posts = dict(con.execute("""SELECT split_part(replace(source_file, 'backfill/', ''), '-', 1), count(*)
                                FROM x_posts WHERE source_file LIKE 'backfill/%' GROUP BY 1""").fetchall())
    rows = con.execute("""
        SELECT split_part(replace(o.source_file, 'backfill/', ''), '-', 1) g, o.mention_id, m.player, o.status,
               o.team_code, o.game_date, o.lead_vs_official_min, o.already_known, p.posted_at
        FROM x_backtest_official o JOIN x_mentions m USING (mention_id) JOIN x_posts p ON p.id = m.post_id
        ORDER BY g, p.posted_at""").fetchall()
    ev = {}
    for mid, role, lead_hi, cents in con.execute(
            "SELECT mention_id, role, lead_min_hi, cents FROM x_backtest_events").fetchall():
        ev.setdefault(mid, []).append((role, lead_hi, cents))
    games: dict[str, dict] = {}
    for g, mid, player, status, team, gd, lead, known, _posted in rows:
        G = games.setdefault(g, {"game": g, "date": str(gd) if gd else None, "teams": set(), "posts": posts.get(g, 0),
                                 "mentions": [], "first_keys": set(), "first": []})
        G["teams"].add(team)
        rec = {"player": player, "status": status, "lead": lead, "known": bool(known), "events": ev.get(mid, [])}
        G["mentions"].append(rec)
        k = (player, status)
        if k not in G["first_keys"]:
            G["first_keys"].add(k)
            G["first"].append(rec)
    out = []

    def stats(recs):
        leads = [r["lead"] for r in recs if r["lead"] is not None]
        d = {"n": len(recs), "n_official": len(leads), "median_lead_min": _med(leads),
             "led_share": (sum(x > 0 for x in leads) / len(leads)) if leads else None,
             "already_known": sum(r["known"] for r in recs)}
        for role in ("game", "player", "teammate"):
            es = [e for r in recs for e in r["events"] if e[0] == role]
            moved = [e for e in es if e[1] is not None]
            d[f"k_{role}"] = {"n": len(es), "moved": len(moved), "median_min": _med([e[1] for e in moved]),
                              "median_cents": _med([abs(e[2]) for e in moved])}
        return d

    for g in sorted(games):
        G = games[g]
        out.append({"game": g, "date": G["date"], "teams": "/".join(sorted(G["teams"])), "posts": G["posts"],
                    "players": sorted({f"{r['player']} ({r['status']})" for r in G["first"]}),
                    "all": stats(G["mentions"]), "earliest": stats(G["first"])})
    for g, n in posts.items():  # games with posts but no credible mentions (or no posts at all)
        if g not in games:
            out.append({"game": g, "date": None, "teams": "", "posts": n, "players": [], "all": None, "earliest": None})
    return sorted(out, key=lambda r: r["game"])


# ---------------------------------------------------------------- placebo baseline for Kalshi "reactions"

def placebo(con, kh: KalshiHistory | None = None, offsets_min: tuple[int, ...] = (120, 180, 240),
            horizons: tuple[int, ...] = (5, 15, 30, 60)) -> dict:
    """Base rate of a >= 2c Kalshi move within N minutes at times WITHOUT a post (same markets, same game day,
    `offsets_min` before each post), vs the same measure after posts. Uses the cached game-day candle windows."""
    kh = kh or KalshiHistory()
    rows = con.execute("""SELECT e.role, e.ticker, e.series, e.posted_at, e.tip, o.game_date, e.lead_min_hi,
                                 coalesce(o.already_known, FALSE) known, o.lead_vs_official_min
                          FROM x_backtest_events e JOIN x_backtest_official o USING (mention_id)
                          WHERE o.game_date IS NOT NULL AND e.tip IS NOT NULL""").fetchall()
    out: dict = {}
    for role in ("game", "player", "teammate"):
        rs = [r for r in rows if r[0] == role]
        if not rs:
            continue
        fresh = [r for r in rs if r[8] is not None and r[8] > 0]
        known = [r for r in rs if r[7]]
        pl: list[float | None] = []
        for _, ticker, series, posted, tip, gd, *_ in rs:
            for off in offsets_min:
                t = posted - dt.timedelta(minutes=off)
                if t < dt.datetime.combine(gd - dt.timedelta(days=1), dt.time(17, 30), ET):
                    continue
                r = kalshi_reaction(kh, ticker, series, t, tip, game_date=gd)
                if r is not None:
                    pl.append(r.get("lead_min_hi"))

        def share(vals, h):
            return round(sum(1 for v in vals if v is not None and v <= h) / len(vals), 3) if vals else None

        out[role] = {
            "n_after_posts": len(rs), "n_fresh": len(fresh), "n_already_known": len(known), "n_placebo": len(pl),
            **{f"moved_within_{h}m": {"all_posts": share([r[6] for r in rs], h),
                                      "fresh_posts": share([r[6] for r in fresh], h),
                                      "known_posts": share([r[6] for r in known], h),
                                      "placebo": share(pl, h)} for h in horizons}}
    return out
