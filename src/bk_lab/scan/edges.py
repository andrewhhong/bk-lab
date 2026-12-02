"""+EV edge scanner: retail prices vs the consensus fair line. Analysis only; alerts go to the operator.

Every edge >= min_edge with a sharp/exchange-quality fair basis is written to `paper_trades` (strategy
"edge_scan"), whether or not anyone bets it, so CLV can judge the strategy. Alerts to the operator are capped per day
(account protection: retail limits "odds discrepancy" bettors and can void bets at odds "not updated after changed
circumstances"; see docs/research/community-reddit.md). Boosts are the account-safe channel.

Near-edges in [watch_min_edge, min_edge) (default 1-2%) form a watchlist: paper-logged under strategy "edge_watch"
(so CLV can say whether the 2% bar is right) and published to the feed when feed.emit_tier is on. Never alerted.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import asdict, dataclass

from bk_lab import odds, sizing
from bk_lab.config import Config
from bk_lab.fair import engine, resolve


@dataclass
class Flag:
    trade_id: str
    flagged_at: dt.datetime
    league: str
    event_key: str
    start_time: dt.datetime | None
    market: str
    period: str
    participant: str | None
    selection: str
    line: float | None
    book_decimal: float
    book_american: float
    book_price_ts: dt.datetime
    fair_prob: float
    fair_basis: str
    fair_quality: str
    fair_books: list[str]
    edge: float
    kelly: float  # full-Kelly fraction: the ranking key (operator: 1/4 Kelly ranks within the configured stake band)
    stake: float
    stake_note: str
    label: str = "estimate"
    tier: str = "edge"  # edge (>= min_edge) | watch (watch_min_edge <= edge < min_edge)
    book: str = "retail"


def _trade_id(key, market, period, part, sel, line, dec, day, tier: str = "edge") -> str:
    raw = f"{key}|{market}|{period}|{part}|{sel}|{line}|{dec:.4f}|{day}"
    # distinct prefix: a watch row never blocks the same line/price being logged as an edge later
    return ("es_" if tier == "edge" else "ew_") + hashlib.sha1(raw.encode()).hexdigest()[:16]


ALERTS_DDL = """CREATE TABLE IF NOT EXISTS alerts (
    alert_id VARCHAR PRIMARY KEY, created_at TIMESTAMPTZ, kind VARCHAR, event_key VARCHAR, edge DOUBLE,
    payload VARCHAR)"""


def scan(con, cfg: Config, now: dt.datetime | None = None, horizon_h: float = 36.0) -> list[Flag]:
    """Edges >= min_edge, best first."""
    return scan_tiers(con, cfg, now, horizon_h)[0]


def scan_tiers(con, cfg: Config, now: dt.datetime | None = None, horizon_h: float = 36.0,
               stats: dict | None = None) -> tuple[list[Flag], list[Flag]]:
    """(edges >= min_edge, watchlist in [watch_min_edge, min_edge)), each best first.
    `stats`, if given, is filled with coverage counts: fresh retail prices, matched to a fair price, sharp/exchange
    quality, by league and market group."""
    now = now or dt.datetime.now(dt.UTC)
    st_ = stats if stats is not None else {}
    st_.update(book_fresh=0, book_matched=0, by_league={})
    sc, sz = cfg.scan, cfg.sizing
    events = con.execute(
        """SELECT league, event_key, min(start_time) FROM odds_snapshots
           WHERE source='pinnacle' AND start_time > ? AND start_time <= ? AND ts >= ? - INTERVAL 2 HOUR
           GROUP BY 1, 2""", [now, now + dt.timedelta(hours=horizon_h), now]).fetchall()
    for lg in sorted({e[0] for e in events}):
        resolve.resolve(con, lg)
    flags: list[Flag] = []
    for league, key, start in events:
        target = set(sc.target_books)
        book_rows = [r for r in engine.latest_rows(con, engine._keys(con, key), now, sc.max_book_age_min)
                     if r["book"] in target and r["price_decimal"]]
        if not book_rows:
            continue
        lines = engine.fair_lines(con, key, now)
        for r in book_rows:
            grp = ("props" if r["market"].startswith("player_") else "team_totals" if r["market"] == "team_total"
                   else "alts" if r.get("is_alternate") else "main")
            cell = st_["by_league"].setdefault(league, {}).setdefault(grp, [0, 0])  # [fresh, matched]
            cell[0] += 1
            st_["book_fresh"] += 1
            part = engine._norm_player(r["participant"]) if r["market"].startswith("player_") else r["participant"]
            hit = engine.fair_at_ex(lines, r["market"], r["period"], r["selection"], r["line"], part)
            if not hit:
                continue
            p, how, used = hit
            quality = engine.quality_of(used)
            if quality not in sc.require_quality:
                continue
            cell[1] += 1
            st_["book_matched"] += 1
            dec = r["price_decimal"]
            if dec > sc.max_decimal:
                continue  # longshot cap (favourite-longshot bias makes their CLV unreliable)
            edge = odds.ev(p, dec)
            floor = min(sc.min_edge, sc.watch_min_edge)
            if edge < floor:
                continue
            tier = "edge" if edge >= sc.min_edge else "watch"
            st = sizing.size(p, dec, sz.bankroll, sz.kelly_fraction, sz.min_stake, sz.max_stake)
            books = sorted({b.book for f in used for b in f.books if b.weight > 0})
            flags.append(Flag(
                _trade_id(key, r["market"], r["period"], part, r["selection"], r["line"], dec, now.date(), tier),
                now, league, key, start, r["market"], r["period"], part, r["selection"], r["line"], dec,
                round(odds.decimal_to_american(dec)), r["ts"], p, how, quality, books, edge, st.kelly_full, st.stake,
                st.note, tier=tier, book=r["book"]))
    flags.sort(key=lambda f: (-f.kelly, -f.edge))  # Kelly ranks; alerts take the top of this list
    return [f for f in flags if f.tier == "edge"], [f for f in flags if f.tier == "watch"]


def record_watch(con, watch: list[Flag]) -> int:
    """Paper-log near-edges as strategy edge_watch (CLV-tracked, never alerted)."""
    _paper_log(con, [f for f in watch if f.tier == "watch"], "edge_watch")
    return len(watch)


def _paper_log(con, flags: list[Flag], strategy: str) -> None:
    for f in flags:
        con.execute(
            """INSERT INTO paper_trades (trade_id, flagged_at, strategy, league, event_key, market, period,
                   participant, selection_code, line, book, price_taken, fair_prob_at_bet, fair_source, edge, stake,
                   notes)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
            [f.trade_id, f.flagged_at, strategy, f.league, f.event_key, f.market, f.period, f.participant,
             f.selection, f.line, f.book, f.book_decimal, f.fair_prob,
             f"consensus[{','.join(f.fair_books)}] {f.fair_basis}", f.edge, f.stake, f"quality={f.fair_quality}"])


def record(con, flags: list[Flag], cfg: Config, now: dt.datetime | None = None, alert: bool = True) -> list[Flag]:
    """Paper-log every flag; return the (capped) subset that becomes new operator alerts today.
    alert=False (scheduled scans) only paper-logs: alerts are left for the operator's own `bk scan`, so the daily cap
    is never spent on alerts nobody reads."""
    now = now or dt.datetime.now(dt.UTC)
    con.execute(ALERTS_DDL)
    flags = [f for f in flags if f.tier == "edge"]  # the watchlist is never alerted
    _paper_log(con, flags, "edge_scan")
    if not alert:
        return []
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    sent_today = con.execute("SELECT count(*) FROM alerts WHERE kind='edge' AND created_at >= ?",
                             [day_start]).fetchone()[0]
    already = {r[0] for r in con.execute("SELECT alert_id FROM alerts").fetchall()}
    budget = max(0, cfg.scan.max_alerts_per_day - sent_today)
    new = []
    seen_events = set()
    for f in flags:
        if budget <= 0:
            break
        if f.trade_id in already or f.event_key in seen_events:  # at most one alert per event per scan
            continue
        con.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?)",
                    [f.trade_id, now, "edge", f.event_key, f.edge, json.dumps(asdict(f), default=str)])
        new.append(f)
        seen_events.add(f.event_key)
        budget -= 1
    return new


def to_markdown(flags: list[Flag], n_total: int) -> str:
    if not flags:
        return f"No new edge alerts ({n_total} flags paper-logged)."
    out = [f"**Edge alerts** (estimates; {len(flags)} of {n_total} flags; daily cap applies):"]
    for f in flags:
        who = f" {f.participant}" if f.participant else ""
        ln = "" if f.line is None else f" {f.line:+g}" if f.market == "spread" else f" {f.line:g}"
        out.append(f"- {f.event_key} {f.period} {f.market}{who}: **{f.selection}{ln} @ {f.book} {f.book_american:+.0f}**"
                   f" | fair {f.fair_prob:.3f} ({f.fair_quality}: {','.join(f.fair_books)}; {f.fair_basis})"
                   f" | edge {f.edge:+.1%} | Kelly {f.kelly:.1%} | stake ${f.stake:g} ({f.stake_note})"
                   f" | retail price seen {f.book_price_ts:%H:%M}Z, re-check before betting")
    return "\n".join(out)
