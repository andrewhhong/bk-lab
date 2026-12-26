"""Lab feed for the a consumer's read-only Lab view: data/feed/lab.json.

Contract: schemas/lab-feed.v1.json (camelCase; the consumer's spec). Every write is validated against it and
must be <= 512KB; an invalid document is never written (the previous file stays). Prices are American
integers, evPct/*Pct are percents. All numbers are ESTIMATES. Docs: docs/feed.md.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import tempfile
from functools import cache
from pathlib import Path

import jsonschema

from bk_lab import config, odds, teams
from bk_lab.clv import report
from bk_lab.names import norm_player

log = logging.getLogger(__name__)

SCHEMA_PATH = config.ROOT / "schemas" / "lab-feed.v1.json"
NOTES_PATH = config.ROOT / "config" / "feed_notes.json"
MAX_BYTES = 512 * 1024
SCHEMA_VERSION = 1
SUGGESTION_STRATEGIES = ("edge_scan", "injury_latency")
WATCH_STRATEGY = "edge_watch"  # near-edges and held picks; published only when feed.emit_tier is on (tier = "watch")
PILOT_STRATEGY = "kalshi_exact_pilot"  # scan.edges.PILOT_STRATEGY; published only while kalshi_pilot.enabled
MAX_SUGGESTIONS = 200
STAT_NAMES = {"player_points": "points", "player_rebounds": "rebounds", "player_assists": "assists",
              "player_threes": "threes", "player_pra": "pts+reb+ast"}


class FeedError(ValueError):
    pass


@cache
def _validator() -> jsonschema.Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text())
    return jsonschema.Draft202012Validator(schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)


def validate(doc: dict) -> list[str]:
    return [f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}" for e in _validator().iter_errors(doc)]


def iso(t: dt.datetime | None) -> str | None:
    if t is None:
        return None
    return t.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def american(decimal: float) -> int:
    a = round(odds.decimal_to_american(decimal))
    return 100 if -100 < a < 100 else a  # rounding at even money


def _q(con, sql, params=None):
    try:
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
    except Exception as e:  # noqa: BLE001 - optional tables may not exist yet
        log.debug("feed query skipped: %s", e)
        return []


def _event_info(con, key: str) -> tuple[str, dt.datetime | None]:
    """('AWAY @ HOME', start) from the anchored snapshot rows; falls back to the key's team slugs."""
    league = key.split(":")[0]
    rows = _q(con, """SELECT home, away, min(start_time) st FROM odds_snapshots
                      WHERE event_key = ? AND home IS NOT NULL AND away IS NOT NULL GROUP BY 1, 2
                      ORDER BY count(*) DESC LIMIT 1""", [key])
    if rows:
        h, a = rows[0]["home"], rows[0]["away"]
        hc, ac = teams.canon(league, h), teams.canon(league, a)
        known = teams.is_known(league, h) and teams.is_known(league, a)
        return (f"{ac} @ {hc}" if known else f"{a} @ {h}"), rows[0]["st"]
    pair = key.split(":", 2)[2].replace("~", " vs ")
    return pair, None


def _selection_text(market: str, sel: str, line, participant) -> str:
    who = f"{participant} " if participant else ""
    if sel in ("over", "under"):
        s = f"{who}{sel.title()}"
    else:
        s = f"{who}{sel}"
    if line is not None and market != "moneyline":
        s += f" {line:+g}" if market == "spread" else f" {line:g}"
    return s


def _band(stake: float | None, cfg: config.Config) -> float:
    lo, hi = cfg.sizing.min_stake, cfg.sizing.max_stake or cfg.sizing.min_stake
    return float(min(max(stake or lo, lo), hi))


def _status(con, t: dict, start: dt.datetime | None, now: dt.datetime, max_age_min: float) -> tuple[str, str | None]:
    """live = the retail price we flagged is still the latest, fresh, and the game hasn't started."""
    if start and start <= now:
        return "gone", iso(start)
    rows = _q(con, """SELECT ts, price_decimal, participant FROM odds_snapshots
                      WHERE event_key = ? AND book = 'retail' AND market = ? AND coalesce(period,'game') = ?
                        AND selection = ? AND line IS NOT DISTINCT FROM ? AND ts >= ? ORDER BY ts""",
               [t["event_key"], t["market"], t["period"] or "game", t["selection_code"], t["line"], t["flagged_at"]])
    if t["participant"]:
        rows = [r for r in rows if norm_player(r["participant"]) == norm_player(t["participant"])]
    moved = next((r for r in rows if r["price_decimal"] and abs(r["price_decimal"] - t["price_taken"]) > 1e-6
                  and r["price_decimal"] < t["price_taken"]), None)
    if moved:
        return "gone", iso(moved["ts"])
    last = rows[-1]["ts"] if rows else t["flagged_at"]
    if (now - last).total_seconds() > max_age_min * 60:
        return "gone", iso(last)
    return "live", None


def _keys(con, key: str) -> list[str]:
    rows = _q(con, "SELECT source_key FROM event_map WHERE canonical_key = ?", [key])
    return [key] + [r["source_key"] for r in rows if r["source_key"] != key]


def _same_line_rows(con, t: dict, book: str, lo: dt.datetime, hi: dt.datetime) -> list[dict]:
    keys = _keys(con, t["event_key"])
    rows = _q(con, f"""SELECT ts, price_decimal, participant FROM odds_snapshots
                       WHERE event_key IN ({",".join("?" * len(keys))}) AND book = ? AND market = ?
                         AND coalesce(period, 'game') = ? AND selection = ? AND line IS NOT DISTINCT FROM ?
                         AND ts BETWEEN ? AND ? AND price_decimal > 1 ORDER BY ts""",
               [*keys, book, t["market"], t["period"] or "game", t["selection_code"], t["line"], lo, hi])
    if t["participant"]:
        rows = [r for r in rows if norm_player(r["participant"]) == norm_player(t["participant"])]
    return rows


def _reason(con, t: dict, now: dt.datetime) -> dict:
    """Drill-down from data the lab holds: sharp source + its price at flag time, retail line history, injury news."""
    r: dict = {}
    src = t.get("fair_source") or ""
    books = src[src.find("[") + 1:src.find("]")].split(",") if "consensus[" in src else []
    sharp = "pinnacle" if "pinnacle" in books else (books[0] if books else None)
    if sharp is None and src.startswith("model:"):
        has_pin = _same_line_rows(con, t, "pinnacle", t["flagged_at"] - dt.timedelta(hours=12), t["flagged_at"])
        sharp = "pinnacle" if has_pin else None
    if sharp:
        r["sharpBook"] = sharp
        rows = _same_line_rows(con, t, sharp, t["flagged_at"] - dt.timedelta(hours=12), t["flagged_at"])
        if rows:
            r["sharpPrice"] = american(rows[-1]["price_decimal"])
    moves, last = [], None
    for row in _same_line_rows(con, t, "retail", t["flagged_at"] - dt.timedelta(hours=6), now):
        a = american(row["price_decimal"])
        if a != last:
            moves.append({"at": iso(row["ts"]), "price": a})
            last = a
    if moves:
        r["lineMovement"] = moves[-50:]
    if t["strategy"] == "injury_latency" and t.get("notes"):
        head = t["notes"].split(";")[0].strip()  # "out <player>" / "return <player>"
        direction, _, player = head.partition(" ")
        ch = _q(con, """SELECT team_code, old_status, new_status, detected_at FROM injury_changes
                        WHERE player = ? AND detected_at <= ? ORDER BY detected_at DESC LIMIT 1""",
                [player, t["flagged_at"]])
        if ch:
            c = ch[0]
            r["injuryContext"] = (f"{player} ({c['team_code']}) {c['old_status'] or 'Not listed'} → {c['new_status']}"
                                  f" at {c['detected_at'].astimezone(dt.UTC):%H:%MZ}"
                                  + ("; retail price predates the news" if "book_stale=True" in t["notes"] else ""))
        elif player:
            r["injuryContext"] = f"{player} {'ruled out' if direction == 'out' else 'returning'}"
    note = "; ".join(x for x in (src, t.get("notes")) if x)
    if note:
        r["notes"] = note[:500]
    return r


def suggestions(con, cfg: config.Config, now: dt.datetime, lookback_h: float = 24) -> list[dict]:
    """Every flagged edge (>= its EV bar, scan/bars.py) from the last `lookback_h`, ranked by EV: live first, then
    gone, each by evPct descending. With feed.emit_tier on, each row carries tier edge|watch and the watchlist
    (near-edges and held picks) is added. injury_latency rows are published only while scan.enable_injury_latency
    is on (retired by default), the Kalshi-exact pilot's only while kalshi_pilot.enabled."""
    strategies = tuple(st for st in SUGGESTION_STRATEGIES if st != "injury_latency" or cfg.scan.enable_injury_latency)
    strategies += (PILOT_STRATEGY,) if cfg.kalshi_pilot.enabled else ()
    strategies += (WATCH_STRATEGY,) if cfg.feed.emit_tier else ()
    rows = _q(con, f"""SELECT * FROM paper_trades WHERE strategy IN ({",".join("?" * len(strategies))})
                       AND flagged_at >= ? ORDER BY edge DESC NULLS LAST, flagged_at DESC LIMIT 500""",
              [*strategies, now - dt.timedelta(hours=lookback_h)])
    out = []
    for t in rows:
        if not t["fair_prob_at_bet"] or not 0 < t["fair_prob_at_bet"] < 1 or not t["price_taken"]:
            continue
        game, start = _event_info(con, t["event_key"])
        status, gone_at = _status(con, t, start, now, cfg.scan.max_book_age_min * 2)
        s = {"id": t["trade_id"], "league": t["league"] or t["event_key"].split(":")[0], "game": game,
             "market": t["market"],
             "selection": _selection_text(t["market"], t["selection_code"], t["line"], t["participant"]),
             "bookPrice": american(t["price_taken"]), "fairPrice": american(1 / t["fair_prob_at_bet"]),
             "evPct": round((t["edge"] if t["edge"] is not None else
                             t["fair_prob_at_bet"] * t["price_taken"] - 1) * 100, 1),
             "stake": _band(t["stake"], cfg), "strategy": t["strategy"], "flaggedAt": iso(t["flagged_at"]),
             "status": status}
        if start:
            s["startsAt"] = iso(start)
        if gone_at:
            s["goneAt"] = gone_at
        if cfg.feed.emit_tier:
            s["tier"] = "watch" if t["strategy"] == WATCH_STRATEGY else "edge"
        reason = _reason(con, t, now)
        if reason:
            s["reason"] = reason
        out.append(s)
    out.sort(key=lambda s: (s["status"] != "live", s.get("tier") == "watch", -s["evPct"]))
    return out[:MAX_SUGGESTIONS]


def boosts(con, cfg: config.Config, now: dt.datetime, lookback_h: float = 24) -> list[dict]:
    out = []
    for a in _q(con, "SELECT * FROM alerts WHERE kind = 'boost' AND created_at >= ? ORDER BY created_at DESC",
                [now - dt.timedelta(hours=lookback_h)]):
        p = json.loads(a["payload"])
        if (not p.get("ev_independent") or p["ev_independent"] <= 0 or not p.get("fair_prob_independent")
                or p["ev_independent"] < cfg.scan.boost_min_edge):
            continue  # only +EV boosts that clear the boost bar
        legs = p.get("legs", [])
        key = next((leg.get("event_key") for leg in legs if leg.get("event_key")), None)
        game, start = _event_info(con, key) if key else (" + ".join(leg["description"] for leg in legs)[:120], None)
        status, gone_at = ("gone", iso(start)) if start and start <= now else ("live", None)
        b = {"id": a["alert_id"], "league": key.split(":")[0] if key else "other", "game": game or "boost",
             "market": "parlay" if len(legs) > 1 else "single",
             "selection": " + ".join(leg["description"] for leg in legs)[:200] or "boost",
             "bookPrice": american(p["boosted_decimal"]), "fairPrice": american(1 / p["fair_prob_independent"]),
             "evPct": round(p["ev_independent"] * 100, 1),
             "stake": _band((p.get("stake") or {}).get("stake"), cfg), "strategy": "boost",
             "flaggedAt": iso(a["created_at"]), "status": status,
             "boostName": p.get("name") or f"{p['boost'] * 100:g}% profit boost",
             "originalPrice": american(p["book_decimal"])}
        srcs = [leg.get("fair_source", "") for leg in legs]
        reason = {"notes": "; ".join(f"leg {leg['description']}: fair {leg['fair_prob']:.3f} ({leg.get('fair_source')})"
                                     for leg in legs)[:500]}
        if any(x.startswith("consensus") for x in srcs):
            reason["sharpBook"] = "consensus"
        elif any(x.startswith("devig") for x in srcs):
            reason["sharpBook"] = "supplied sharp odds"
        b["reason"] = reason
        if start:
            b["startsAt"] = iso(start)
        if gone_at:
            b["goneAt"] = gone_at
        out.append(b)
    return out


def injuries(con, now: dt.datetime, lookback_h: float = 24) -> list[dict]:
    out = []
    alerts = {a["change_id"]: json.loads(a["payload"]) for a in _q(con, "SELECT change_id, payload FROM injury_alerts")}
    for ch in _q(con, """SELECT * FROM injury_changes WHERE detected_at >= ? ORDER BY detected_at DESC LIMIT 100""",
                 [now - dt.timedelta(hours=lookback_h)]):
        props = []
        for tm in (alerts.get(ch["change_id"]) or {}).get("teammates", []):
            for v in tm.get("props", []):
                if not v.get("book_over"):
                    continue  # repriced is only knowable where we hold retail prices
                now_rows = _q(con, """SELECT price_decimal, line FROM odds_snapshots WHERE book='retail'
                                      AND market=? AND event_key LIKE ? AND selection='over' AND ts > ?
                                      ORDER BY ts DESC LIMIT 50""",
                              [v["market"], f"%{ch['team_code']}%", ch["detected_at"]])
                lat = _q(con, """SELECT participant, first_change_ts FROM repricing_latency WHERE change_id=?
                                 AND book='retail' AND market=?""", [ch["change_id"], v["market"]])
                repriced = any(norm_player(r["participant"]) == norm_player(v["player"]) and r["first_change_ts"]
                               for r in lat)
                item = {"market": f"{v['player']} {STAT_NAMES.get(v['market'], v['market'])}", "line": v["line"],
                        "bookPriceBefore": american(v["book_over"]), "repriced": bool(repriced)}
                cur = [r for r in now_rows if r["price_decimal"]]
                if cur:
                    item["bookPriceNow"] = american(cur[0]["price_decimal"])
                    item["repriced"] = item["repriced"] or cur[0]["line"] != v["line"] or \
                        abs(cur[0]["price_decimal"] - v["book_over"]) > 1e-6
                props.append(item)
        out.append({"id": ch["change_id"], "league": "nba", "player": ch["player"], "team": ch["team_code"],
                    "oldStatus": ch["old_status"] or "Not listed", "newStatus": ch["new_status"] or "Unknown",
                    "changedAt": iso(ch["detected_at"]), "props": props})
    return out


def _series(con, table: str, strategy: str, where: str = "TRUE", params: list | None = None) -> list[dict]:
    default = "manual" if table == "bet_log" else "unknown"
    ts_col = "placed_at" if table == "bet_log" else "flagged_at"
    rows = _q(con, f"""SELECT CAST(timezone('America/New_York', {ts_col}) AS DATE) d, avg(clv) m, count(*) n
                       FROM {table} WHERE clv IS NOT NULL AND close_quality IN ('sharp', 'exchange')
                         AND coalesce(strategy, '{default}') = ? AND {ts_col} IS NOT NULL AND ({where})
                       GROUP BY 1 ORDER BY 1""", [strategy, *(params or [])])
    return [{"date": r["d"].isoformat(), "avgClvPct": round(r["m"] * 100, 2), "n": r["n"]} for r in rows][-120:]


def _stat_row(st: dict, kind: str, now: dt.datetime, series: list[dict]) -> dict | None:
    if st["n_headline"] < 1 or st["mean_clv"] is None:
        return None
    row = {"strategy": st["strategy"], "kind": kind, "n": st["n_headline"], "avgClvPct": round(st["mean_clv"] * 100, 2),
           "beatClosePct": round((st["beat_close_rate"] or 0) * 100, 1), "updatedAt": iso(now)}
    if st["ci95"]:
        row["ciLowPct"], row["ciHighPct"] = (round(x * 100, 2) for x in st["ci95"])
    if series:
        row["series"] = series
    return row


def clv_rows_by_kind(con, now: dt.datetime, backtest_cache: Path | None = None) -> list[dict]:
    """One row per (strategy, kind); a row never mixes kinds. kind: live = real bets (bet_log), paper = lab-flagged
    edges tracked without betting (paper_trades), backtest = historical (cached soccer study) or the latest replay
    run per strategy on our own snapshots (strategy name suffixed _replay)."""
    out = []
    for table, kind in (("bet_log", "live"), ("paper_trades", "paper")):
        for st in report.strategy_stats(con, table):
            r = _stat_row(st, kind, now, _series(con, table, st["strategy"]))
            if r:
                out.append(r)
    latest = _q(con, """SELECT strategy, arg_max(run_id, flagged_at) run_id FROM backtest_trades
                        WHERE clv IS NOT NULL GROUP BY 1""")
    for lr in latest:
        for st in report.strategy_stats_where(con, "backtest_trades", "run_id = ?", [lr["run_id"]]):
            r = _stat_row(st, "backtest", now,
                          _series(con, "backtest_trades", st["strategy"], "run_id = ?", [lr["run_id"]]))
            if r:
                r["strategy"] = f"{r['strategy']}_replay"
                out.append(r)
    from bk_lab.backtest import summary

    cached, computed_at = summary.load(backtest_cache) if backtest_cache else ([], None)
    for c in cached:
        r = {k: c[k] for k in ("strategy", "kind", "n", "avgClvPct", "beatClosePct", "series", "ciLowPct", "ciHighPct")
             if k in c}
        if computed_at:
            r["updatedAt"] = iso(computed_at)
        if r.get("n", 0) >= 1:
            out.append(r)
    return out


def clv_rows(con, now: dt.datetime, emit_kind: bool = False, backtest_cache: Path | None = None) -> list[dict]:
    """Format per-kind rows for the feed. emit_kind=False (default until your consumer accepts clv[].kind) puts the
    kind in the strategy name instead: "edge_scan (backtest)"."""
    out = []
    for r in clv_rows_by_kind(con, now, backtest_cache):
        r = dict(r)
        if not emit_kind:
            r["strategy"] = f"{r['strategy']} ({r.pop('kind')})"
        out.append(r)
    return out


def notes() -> list[dict]:
    return json.loads(NOTES_PATH.read_text()) if NOTES_PATH.exists() else []


def build(con, cfg: config.Config | None = None, now: dt.datetime | None = None) -> dict:
    cfg = cfg or config.load()
    now = now or dt.datetime.now(dt.UTC)
    return {"schemaVersion": SCHEMA_VERSION, "generatedAt": iso(now), "suggestions": suggestions(con, cfg, now),
            "boosts": boosts(con, cfg, now), "injuries": injuries(con, now), "clv": clv_rows(con, now, cfg.feed.emit_clv_kind,
                                                                         cfg.db_path.parent / "results" / "backtest_clv.json"),
            "notes": notes()}


def write(con, path: Path | None = None, cfg: config.Config | None = None, now: dt.datetime | None = None) -> Path:
    """Build, validate, size-check and atomically write the feed. Raises FeedError (and writes nothing) if invalid."""
    cfg = cfg or config.load()
    path = path or cfg.db_path.parent / "feed" / "lab.json"
    doc = build(con, cfg, now)
    errs = validate(doc)
    if errs:
        raise FeedError("feed failed schema validation: " + "; ".join(errs[:10]))
    data = json.dumps(doc, indent=1, ensure_ascii=False).encode()
    if len(data) > MAX_BYTES:
        raise FeedError(f"feed is {len(data)} bytes > {MAX_BYTES}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".lab.", suffix=".json")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return path
