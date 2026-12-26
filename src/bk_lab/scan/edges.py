"""+EV edge scanner: retail prices vs the consensus fair line. Analysis only; alerts go to the operator.

Every edge >= min_edge with a sharp/exchange-quality fair basis is written to `paper_trades` (strategy
"edge_scan"), whether or not anyone bets it, so CLV can judge the strategy. Alerts to the operator are capped per day
(account protection: retail limits "odds discrepancy" bettors and can void bets at odds "not updated after changed
circumstances"; see docs/research/community-reddit.md). Boosts are the account-safe channel.

Near-edges in [watch_min_edge, min_edge) (default 1-2%) form a watchlist: paper-logged under strategy "edge_watch"
(so CLV can say whether the 2% bar is right) and published to the feed when feed.emit_tier is on. Never alerted.

EV bars (scan/bars.py, docs/status/2026-12-25-profitability-upgrades.md): the bar depends on the pick's class (core
2%, sharp-fair prop Unders 1.5%, longshots 3.25%, prop Overs and team-total Unders 5%) and on an open sweep window,
and is judged on the lowest of the consensus, power and multiplicative EVs. A pick at or above the watch floor that
is not an edge joins the watchlist with the reason in Flag.hold (below its bar, de-vig methods disagree,
exchange-only, a paused yes-only scorer prop, injury news inside the guard window, deferred by a sweep):
paper-logged, never alerted. The Kalshi-exact pilot (config [kalshi_pilot], off by default) lifts qualifying
exchange-only picks into their own tier and strategy.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import asdict, dataclass

from bk_lab import odds, sizing
from bk_lab.config import Config
from bk_lab.fair import engine, resolve
from bk_lab.ingest import nba_injuries
from bk_lab.scan import bars

PILOT_STRATEGY = "kalshi_exact_pilot"  # paper_trades.strategy for the Kalshi-exact pilot; never edge_scan
_ID_PREFIX = {"edge": "es_", "pilot": "kp_"}  # every other tier: ew_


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
    tier: str = "edge"  # edge (clears its bar) | watch (near-edge, or held: see hold) | pilot
    book: str = "retail"
    # EV at this price with every sportsbook in the fair de-vigged by one method; None when that fair can't be built
    ev_mult: float | None = None
    ev_power: float | None = None
    ev_shin: float | None = None
    bar: float | None = None  # the EV bar this pick was judged against (bars.Verdict.bar)
    bar_rule: str | None = None  # core | prop_under | longshot | prop_over | team_total_under
    hold: str | None = None  # why a watch-tier pick is not an edge (bars.HOLDS)
    pilot: str | None = None  # pilot cohort tag (config kalshi_pilot.tag) when tier is pilot


def _trade_id(key, market, period, part, sel, line, dec, day, tier: str = "edge") -> str:
    raw = f"{key}|{market}|{period}|{part}|{sel}|{line}|{dec:.4f}|{day}"
    # distinct prefix: a watch row never blocks the same line/price being logged as an edge later
    return _ID_PREFIX.get(tier, "ew_") + hashlib.sha1(raw.encode()).hexdigest()[:16]


ALERTS_DDL = """CREATE TABLE IF NOT EXISTS alerts (
    alert_id VARCHAR PRIMARY KEY, created_at TIMESTAMPTZ, kind VARCHAR, event_key VARCHAR, edge DOUBLE,
    payload VARCHAR)"""


def scan(con, cfg: Config, now: dt.datetime | None = None, horizon_h: float = 36.0) -> list[Flag]:
    """Edges that clear their EV bar, best first."""
    return scan_tiers(con, cfg, now, horizon_h)[0]


def scan_tiers(con, cfg: Config, now: dt.datetime | None = None, horizon_h: float = 36.0,
               stats: dict | None = None) -> tuple[list[Flag], list[Flag]]:
    """(edges that clear their EV bar, the watchlist: near-edges and held picks), each best first.
    `stats`, if given, is filled with coverage counts: fresh retail prices, matched to a fair price, sharp/exchange
    quality, by league and market group; `holds` (reason -> picks held at the watch tier) and `pilot` (the
    Kalshi-exact pilot's flags, for record_pilot)."""
    now = now or dt.datetime.now(dt.UTC)
    st_ = stats if stats is not None else {}
    st_.update(book_fresh=0, book_matched=0, by_league={}, holds={}, pilot=[])
    sc, sz, pc = cfg.scan, cfg.sizing, cfg.kalshi_pilot
    sweep = bars.active_sweep(sc, now)
    news = nba_injuries.recent_news(con, now, sc.injury_news_guard_min)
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
        rows = engine.event_rows(con, key, now)
        lines = engine.build_fair_lines(rows, key)
        by_method: dict[str, list[engine.FairLine]] | None = None  # built for the event's first candidate only
        guarded = _injury_news(news, league, key)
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
            sel = r["selection"]
            floor = min(bars.class_bar(sc, r["market"], sel, dec, quality).min_edge, sc.watch_min_edge)
            if edge < floor:
                continue
            if by_method is None:
                by_method = {m: engine.build_fair_lines(rows, key, method=m, method_3way=m)
                             for m in bars.DEVIG_METHODS}
            evs = bars.devig_evs(by_method, r["market"], r["period"], sel, r["line"], part, dec)
            pick = dict(market=r["market"], selection=sel, decimal=dec, quality=quality, edge=edge, evs=evs,
                        sweep=sweep, injury_news=guarded)
            v = bars.judge(sc, **pick)
            st = sizing.size(p, dec, sz.bankroll, sz.kelly_fraction, sz.min_stake, sz.max_stake)
            books = sorted({b.book for f in used for b in f.books if b.weight > 0})
            tier, hold, tag = v.tier, v.hold, None
            if hold == "exchange_only":  # no Pinnacle price behind the fair: not an edge (never alerted) ...
                tag = bars.pilot_tag(pc, league=league, market=r["market"], basis=how, quality=quality, books=books,
                                     ev=v.gate_ev, decimal=dec)
                # the pilot lifts this hold and no other: a pick the scorer pause, the injury-news guard or an open
                # sweep would hold anyway stays on the watchlist
                if tag and bars.judge(sc, **pick, exchange_ok=True).hold:
                    tag = None
            if tag:  # ... unless it is one of the pilot's Kalshi-exact picks: its own tier, flat stake
                tier, hold = "pilot", None
                st = sizing.Stake(pc.stake, st.kelly_full, st.raw, f"pilot {tag}: flat ${pc.stake:g}")
            elif hold:
                st_["holds"][hold] = st_["holds"].get(hold, 0) + 1
            flags.append(Flag(
                _trade_id(key, r["market"], r["period"], part, sel, r["line"], dec, now.date(), tier),
                now, league, key, start, r["market"], r["period"], part, sel, r["line"], dec,
                round(odds.decimal_to_american(dec)), r["ts"], p, how, quality, books, edge, st.kelly_full, st.stake,
                st.note, tier=tier, book=r["book"], ev_mult=evs["multiplicative"], ev_power=evs["power"],
                ev_shin=evs["shin"], bar=v.bar, bar_rule=v.rule, hold=hold, pilot=tag))
    flags.sort(key=lambda f: (-f.kelly, -f.edge))  # Kelly ranks; alerts take the top of this list
    st_["pilot"] = [f for f in flags if f.tier == "pilot"]
    return [f for f in flags if f.tier == "edge"], [f for f in flags if f.tier == "watch"]


def _injury_news(news: list[tuple], league: str, key: str) -> bool:
    """True when either team of this event had material injury news inside the guard window (nba_injuries.
    recent_news). A report change listed for another game date of the same team does not count; a beat-writer note
    (no game date) counts for every game of that team in the scan horizon."""
    if not news or league != nba_injuries.LEAGUE:
        return False
    _, day, a, b = resolve.split_key(key)
    return any(team in (a, b) and (game_date is None or game_date.isoformat() == day)
               for team, game_date, _ in news)


def record_watch(con, watch: list[Flag]) -> int:
    """Paper-log near-edges and held picks as strategy edge_watch (CLV-tracked, never alerted)."""
    _paper_log(con, [f for f in watch if f.tier == "watch"], "edge_watch")
    return len(watch)


def _paper_log(con, flags: list[Flag], strategy: str) -> None:
    """Insert each flag once (same line, price and day = same row). Besides the price and fair, a row keeps the
    event's start, the three de-vig EVs, and the hold reason / pilot tag the pick was flagged with."""
    for f in flags:
        con.execute(
            """INSERT INTO paper_trades (trade_id, flagged_at, strategy, league, event_key, market, period,
                   participant, selection_code, line, book, price_taken, fair_prob_at_bet, fair_source, edge, stake,
                   notes, start_time, ev_mult, ev_power, ev_shin, hold_reason, pilot)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
            [f.trade_id, f.flagged_at, strategy, f.league, f.event_key, f.market, f.period, f.participant,
             f.selection, f.line, f.book, f.book_decimal, f.fair_prob,
             f"consensus[{','.join(f.fair_books)}] {f.fair_basis}", f.edge, f.stake, f"quality={f.fair_quality}",
             f.start_time, f.ev_mult, f.ev_power, f.ev_shin, f.hold, f.pilot])


def _pick(f: Flag) -> tuple:
    """What makes two flags the same pick, whatever the price: event, market, period, participant, side, line."""
    return (f.event_key, f.market, f.period or "game", f.participant, f.selection, f.line)


def record_pilot(con, flags: list[Flag], cfg: Config, now: dt.datetime | None = None, alert: bool = True
                 ) -> list[Flag]:
    """Paper-log the Kalshi-exact pilot's flags (scan_tiers stats["pilot"]) under PILOT_STRATEGY with their cohort
    tag; return the picks that are new alerts. Kept apart from edge_scan: own strategy, own alert kind, not counted
    against the daily edge-alert cap (the pilot's own cap is kalshi_pilot.max_picks distinct picks; a pick is
    alerted once per cohort, whatever its later prices).
    Once the cohort is full, a pick already in it keeps being logged at new prices; a new one is logged as what it
    would be without the pilot (watch tier, held exchange-only)."""
    now = now or dt.datetime.now(dt.UTC)
    pc = cfg.kalshi_pilot
    flags = [f for f in flags if f.tier == "pilot"]
    if not flags:
        return []
    con.execute(ALERTS_DDL)
    cohort = {(r[0], r[1], r[2] or "game", r[3], r[4], r[5]) for r in con.execute(
        """SELECT DISTINCT event_key, market, period, participant, selection_code, line FROM paper_trades
           WHERE strategy = ? AND pilot = ?""", [PILOT_STRATEGY, pc.tag]).fetchall()}
    keep, full = [], []
    for f in flags:
        if _pick(f) in cohort or not pc.max_picks or len(cohort) < pc.max_picks:
            cohort.add(_pick(f))
            keep.append(f)
        else:
            f.tier, f.hold, f.pilot = "watch", "exchange_only", None
            f.trade_id = _trade_id(f.event_key, f.market, f.period, f.participant, f.selection, f.line,
                                   f.book_decimal, f.flagged_at.date(), "watch")
            full.append(f)
    _paper_log(con, keep, PILOT_STRATEGY)
    _paper_log(con, full, "edge_watch")
    if not alert:
        return []
    already = {r[0] for r in con.execute("SELECT alert_id FROM alerts WHERE kind = 'pilot'").fetchall()}
    new = []
    for f in keep:
        aid = "kp_" + hashlib.sha1(f"{f.pilot}|{'|'.join(map(str, _pick(f)))}".encode()).hexdigest()[:16]
        if aid in already:
            continue
        already.add(aid)
        con.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?)",
                    [aid, now, "pilot", f.event_key, f.edge, json.dumps(asdict(f), default=str)])
        new.append(f)
    return new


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


def to_markdown(flags: list[Flag], n_total: int, title: str = "Edge alerts", cap: str = "; daily cap applies") -> str:
    if not flags:
        return f"No new {title.lower()} ({n_total} flags paper-logged)."
    out = [f"**{title}** (estimates; {len(flags)} of {n_total} flags{cap}):"]
    for f in flags:
        who = f" {f.participant}" if f.participant else ""
        ln = "" if f.line is None else f" {f.line:+g}" if f.market == "spread" else f" {f.line:g}"
        out.append(f"- {f.event_key} {f.period} {f.market}{who}: **{f.selection}{ln} @ {f.book} {f.book_american:+.0f}**"
                   f" | fair {f.fair_prob:.3f} ({f.fair_quality}: {','.join(f.fair_books)}; {f.fair_basis})"
                   f" | edge {f.edge:+.1%} | Kelly {f.kelly:.1%} | stake ${f.stake:g} ({f.stake_note})"
                   f" | retail price seen {f.book_price_ts:%H:%M}Z, re-check before betting")
    return "\n".join(out)
