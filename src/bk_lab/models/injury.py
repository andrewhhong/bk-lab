"""Injury-news prop pipeline: status change -> teammate projections -> prop alerts; retail repricing-latency log.

Alerts compare our projection (models.redistribution, an ESTIMATE) with the current prop markets we hold:
sharp/exchange fair lines and retail prices (retail only from the operator's inbox drops or ESPN; the lab never reads retail
itself). Paper trades (strategy "injury_latency") are logged when a retail price we hold is +EV against the
*model* probability; CLV then tells us whether the market moved our way (the real test of a latency edge).

Latency log: for each change, for each affected teammate prop at each book, the first observed line/price
change after detection. Resolution is limited by snapshot/drop cadence; that's recorded per row.

RETIRED as a source of picks (docs/status/2026-12-25-profitability-upgrades.md): a model fair right after injury
news overstated the win probability and the flags lost to the close on paper. With scan.enable_injury_latency off
(the default) process_changes logs no paper trades and its alerts are context only (teammate projections, the
latency log and the feed's injuries[] keep working). The edge scanner goes the other way after news: it holds props
in the affected game for scan.injury_news_guard_min (scan/edges.py). True restores the picks, judged by the same
EV bars as the scanner (scan/bars.py).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import asdict, dataclass

from bk_lab import odds, sizing
from bk_lab.config import Config
from bk_lab.ingest.base import ET
from bk_lab.models.redistribution import Projection, redistribute
from bk_lab.names import norm_player
from bk_lab.scan import bars

OUT_STATUSES = {"Out", "Doubtful"}
PROP_STATS = {"player_points": "pts", "player_rebounds": "reb", "player_assists": "ast", "player_threes": "fg3m",
              "player_pra": "pra"}

DDL = """
CREATE TABLE IF NOT EXISTS injury_alerts (
    alert_id VARCHAR PRIMARY KEY, change_id VARCHAR, created_at TIMESTAMPTZ, team_code VARCHAR, absent VARCHAR,
    direction VARCHAR, payload VARCHAR);
CREATE TABLE IF NOT EXISTS repricing_latency (
    change_id VARCHAR, detected_at TIMESTAMPTZ, book VARCHAR, participant VARCHAR, market VARCHAR,
    line_before DOUBLE, price_before DOUBLE, ts_before TIMESTAMPTZ, first_change_ts TIMESTAMPTZ,
    line_after DOUBLE, price_after DOUBLE, latency_min DOUBLE, observed_until TIMESTAMPTZ,
    resolution_min DOUBLE, PRIMARY KEY (change_id, book, participant, market));
"""


def direction_of(old: str | None, new: str | None) -> str | None:
    if new in OUT_STATUSES and old not in OUT_STATUSES:
        return "out"
    if old in OUT_STATUSES and new not in OUT_STATUSES and new is not None:
        return "return"
    return None


@dataclass
class PropView:
    player: str
    market: str
    line: float
    model_p_over: float
    model_mean: float
    market_fair_over: float | None
    market_basis: str | None
    book_over: float | None
    book_under: float | None
    book_ts: dt.datetime | None
    book_stale: bool | None  # True if the retail price we hold predates the news
    best_side: str | None
    model_edge: float | None


def _prop_rows(con, team_key_like: str, player: str, since: dt.datetime):
    """Latest prop rows per book/market/line/side for a player (any event key containing the team code)."""
    cur = con.execute(
        """SELECT * FROM (
             SELECT *, row_number() OVER (PARTITION BY book, market, line, selection ORDER BY ts DESC) rn
             FROM odds_snapshots WHERE market LIKE 'player_%' AND event_key LIKE ? AND ts >= ?)
           WHERE rn = 1""", [f"%{team_key_like}%", since])
    cols = [d[0] for d in cur.description]
    key = norm_player(player)
    recs = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
    return [r for r in recs if norm_player(r["participant"]) == key]


def prop_views(con, proj: Projection, detected_at: dt.datetime, lookback_h: float = 12) -> list[PropView]:
    rows = _prop_rows(con, proj.team, proj.player, detected_at - dt.timedelta(hours=lookback_h))
    groups: dict[tuple, dict[str, dict]] = {}
    for r in rows:
        if r["market"] in PROP_STATS and r["line"] is not None:
            groups.setdefault((r["market"], r["line"]), {}).setdefault(r["book"], {})[r["selection"]] = r
    out = []
    for (market, line), books in groups.items():
        stat = PROP_STATS[market]
        p_model = proj.p_over(stat, line)
        fair, basis = None, None
        sharp = [b for b in ("pinnacle", "kalshi", "polymarket") if b in books and {"over", "under"} <= set(books[b])]
        if sharp:
            b = sharp[0]
            o, u = books[b]["over"], books[b]["under"]
            if b == "pinnacle" and o["price_decimal"] and u["price_decimal"]:
                from bk_lab.fair.devig import power
                fair, basis = power([o["price_decimal"], u["price_decimal"]])[0], "pinnacle power"
            elif o["prob_bid"] is not None and o["prob_ask"] is not None:
                fair, basis = (o["prob_bid"] + o["prob_ask"]) / 2, f"{b} mid"
        bk = books.get("retail", {})
        bk_over, bk_under = (bk.get("over") or {}).get("price_decimal"), (bk.get("under") or {}).get("price_decimal")
        book_ts = max((r["ts"] for r in bk.values()), default=None)
        best, edge = None, None
        for side, price, p in (("over", bk_over, p_model), ("under", bk_under, 1 - p_model)):
            if price:
                e = odds.ev(p, price)
                if edge is None or e > edge:
                    best, edge = side, e
        out.append(PropView(proj.player, market, line, p_model, proj.projection[stat], fair, basis, bk_over, bk_under,
                            book_ts, (book_ts < detected_at) if book_ts else None, best, edge))
    return out


def process_changes(con, changes: list[dict], cfg: Config, min_delta_pts: float = 1.5,
                    min_delta_min: float = 3.0) -> list[dict]:
    """Build alerts for out/return changes. Returns alert payloads. Only with scan.enable_injury_latency on are the
    +EV retail props (by model) paper-logged as injury_latency picks and the alert marked actionable; off, the alert
    is context only."""
    con.execute(DDL)
    live = cfg.scan.enable_injury_latency
    alerts = []
    for ch in changes:
        direction = direction_of(ch.get("old_status"), ch.get("new_status"))
        if not direction or not ch.get("team_code"):
            continue
        as_of = ch["game_date"] or ch["detected_at"].astimezone(ET).date()
        projs = [p for p in redistribute(con, ch["team_code"], ch["player"], as_of, direction)
                 if abs(p.delta["pts"]) >= min_delta_pts or abs(p.delta["min"]) >= min_delta_min]
        if not projs:
            continue
        payload = {"change": {k: str(v) for k, v in ch.items()}, "direction": direction, "actionable": live,
                   "teammates": []}
        for p in projs[:6]:
            views = prop_views(con, p, ch["detected_at"])
            payload["teammates"].append({
                "player": p.player, "n_without": p.n_without,
                "delta": {k: round(v, 2) for k, v in p.delta.items()},
                "projection": {k: round(v, 1) for k, v in p.projection.items()}, "notes": p.notes,
                "props": [asdict(v) for v in views]})
            for v in views:
                if not live or v.model_edge is None or not v.best_side:
                    continue
                price = v.book_over if v.best_side == "over" else v.book_under
                # a model fair has no de-vig behind it: the pick's class bar is judged on the model EV alone
                bar = bars.class_bar(cfg.scan, v.market, v.best_side, price, "model")
                if v.model_edge >= bar.min_edge:
                    pm = v.model_p_over if v.best_side == "over" else 1 - v.model_p_over
                    st = sizing.size(pm, price, cfg.sizing.bankroll, cfg.sizing.kelly_fraction,
                                     cfg.sizing.min_stake, cfg.sizing.max_stake)
                    tid = "inj_" + hashlib.sha1(f"{ch['change_id']}|{p.player}|{v.market}|{v.line}|{v.best_side}"
                                                .encode()).hexdigest()[:16]
                    event_key = con.execute(
                        """SELECT event_key, start_time FROM odds_snapshots WHERE market=? AND line=?
                           AND event_key LIKE ? ORDER BY ts DESC LIMIT 1""", [v.market, v.line, f"%{p.team}%"]).fetchone()
                    if not event_key:
                        continue
                    con.execute(
                        """INSERT INTO paper_trades (trade_id, flagged_at, strategy, league, event_key, market, period,
                               participant, selection_code, line, book, price_taken, fair_prob_at_bet, fair_source,
                               edge, stake, notes, start_time)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
                        [tid, ch["detected_at"], "injury_latency", "nba", event_key[0], v.market, "game", p.player,
                         v.best_side, v.line, "retail", price, pm, "model:redistribution", v.model_edge, st.stake,
                         f"{direction} {ch['player']}; book_stale={v.book_stale}", event_key[1]])
        aid = "ia_" + hashlib.sha1(ch["change_id"].encode()).hexdigest()[:16]
        con.execute("INSERT INTO injury_alerts VALUES (?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                    [aid, ch["change_id"], dt.datetime.now(dt.UTC), ch["team_code"], ch["player"], direction,
                     json.dumps(payload, default=str)])
        alerts.append(payload)
    return alerts


def log_latency(con, now: dt.datetime | None = None, horizon_h: float = 6) -> int:
    """Fill repricing_latency for changes detected in the last `horizon_h` hours (re-computed until settled)."""
    con.execute(DDL)
    now = now or dt.datetime.now(dt.UTC)
    changes = con.execute("""SELECT change_id, detected_at, team_code, player, old_status, new_status
                             FROM injury_changes WHERE detected_at >= ?""", [now - dt.timedelta(hours=horizon_h)]
                          ).fetchall()
    n = 0
    for cid, det, team, player, old, new in changes:
        direction = direction_of(old, new)
        if not direction:
            continue
        mates = {p.player for p in redistribute(con, team, player, det.astimezone(ET).date(), direction)}
        mates.add(player)
        rows = con.execute(
            """SELECT book, participant, market, line, price_decimal, prob_mid, ts FROM odds_snapshots
               WHERE market LIKE 'player_%' AND event_key LIKE ? AND ts >= ? - INTERVAL 6 HOUR AND ts <= ?
                 AND selection = 'over' ORDER BY ts""", [f"%{team}%", det, now]).fetchall()
        series: dict[tuple, list] = {}
        for book, part, market, line, price, mid, ts in rows:
            if norm_player(part) in {norm_player(m) for m in mates}:
                series.setdefault((book, part, market), []).append((ts, line, price if price else mid))
        for (book, part, market), pts in series.items():
            before = [x for x in pts if x[0] <= det]
            after = [x for x in pts if x[0] > det]
            if not before:
                continue
            b = before[-1]
            changed = next((x for x in after if x[1] != b[1] or (x[2] and b[2] and abs(x[2] - b[2]) > 0.02)), None)
            gaps = [(pts[i + 1][0] - pts[i][0]).total_seconds() / 60 for i in range(len(pts) - 1)]
            res = sorted(gaps)[len(gaps) // 2] if gaps else None
            con.execute(
                """INSERT INTO repricing_latency VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT (change_id, book, participant, market) DO UPDATE SET
                     first_change_ts=excluded.first_change_ts, line_after=excluded.line_after,
                     price_after=excluded.price_after, latency_min=excluded.latency_min,
                     observed_until=excluded.observed_until, resolution_min=excluded.resolution_min""",
                [cid, det, book, part, market, b[1], b[2], b[0], changed[0] if changed else None,
                 changed[1] if changed else None, changed[2] if changed else None,
                 (changed[0] - det).total_seconds() / 60 if changed else None,
                 after[-1][0] if after else None, res])
            n += 1
    return n


def settle_props(con, table: str = "paper_trades") -> int:
    """Settle pending player props from box scores. DNP -> void (as books settle them; see research)."""
    from bk_lab.betlog import settle_pnl

    id_col = "bet_id" if table == "bet_log" else "trade_id"
    try:
        rows = con.execute(f"""
            SELECT t.{id_col}, t.market, t.selection_code, t.line, t.price_taken, t.stake, t.participant,
                   t.event_key FROM {table} t
            WHERE t.market LIKE 'player_%' AND coalesce(t.result, 'pending') = 'pending'""").fetchall()
    except Exception:  # noqa: BLE001 - player_games may not exist yet
        return 0
    n = 0
    for rid, market, side, line, price, stake, part, key in rows:
        day = key.split(":")[1]
        pg = con.execute("""SELECT player, dnp, min, pts, reb, ast, fg3m FROM player_games
                            WHERE game_date = ?""", [day]).fetchall()
        rec = next((r for r in pg if norm_player(r[0]) == norm_player(part)), None)
        if rec is None:
            continue
        _, dnp, mn, pts, reb, ast, fg3 = rec
        if dnp or not mn:
            res = "void"
        else:
            val = {"pts": pts, "reb": reb, "ast": ast, "fg3m": fg3, "pra": pts + reb + ast}[PROP_STATS[market]]
            res = "push" if val == line else ("win" if (val > line) == (side == "over") else "loss")
        con.execute(f"UPDATE {table} SET result=?, pnl=? WHERE {id_col}=?",
                    [res, settle_pnl(res, stake, price) if stake else None, rid])
        n += 1
    return n


def to_markdown(alerts: list[dict]) -> str:
    if not alerts:
        return "No injury-driven alerts."
    out = []
    for a in alerts:
        ch = a["change"]
        live = a.get("actionable", True)  # alerts stored before the flag existed were picks
        out.append(f"**{ch['player']} ({ch['team_code']}): {ch['old_status']} → {ch['new_status']}** "
                   f"(detected {ch['detected_at'][:16]}, {ch['source']}). Teammate projections (estimates"
                   + ("):" if live else "; context only, injury_latency picks are retired):"))
        for t in a["teammates"]:
            d = t["delta"]
            out.append(f"- {t['player']}: Δmin {d['min']:+.1f}, Δpts {d['pts']:+.1f}, Δreb {d['reb']:+.1f}, "
                       f"Δast {d['ast']:+.1f} (n_without={t['n_without']}) → proj {t['projection']['pts']:.1f} pts"
                       + (f" [{'; '.join(t['notes'])}]" if t["notes"] else ""))
            for v in t["props"]:
                mk = f"market {v['market_fair_over']:.2f} ({v['market_basis']})" if v["market_fair_over"] else "no sharp"
                bk = ""
                if v["book_over"]:
                    bk = (f"; retail o{odds.decimal_to_american(v['book_over']):+.0f}"
                          + (f"/u{odds.decimal_to_american(v['book_under']):+.0f}" if v["book_under"] else "")
                          + (" (pre-news price)" if v["book_stale"] else ""))
                edge = f"; model edge {v['model_edge']:+.1%} {v['best_side']}" if v["model_edge"] is not None else ""
                if not live:
                    edge = ""  # no pick: the model's edge is not shown as one
                out.append(f"    - {v['market']} {v['line']:g}: model P(over) {v['model_p_over']:.2f}, {mk}{bk}{edge}")
    return "\n".join(out)
