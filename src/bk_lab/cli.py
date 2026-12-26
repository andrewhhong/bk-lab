"""`bk` command line. Analysis only: nothing here places, edits or cancels bets."""

from __future__ import annotations

import datetime as dt
import logging
from pathlib import Path

import typer

from bk_lab import betlog, config, db, snapshot
from bk_lab.ingest import adapters, get_adapter

app = typer.Typer(no_args_is_help=True, add_completion=False, help="bk-lab research CLI (never bets).")
betlog_app = typer.Typer(no_args_is_help=True, help="Bet log import/inspection.")
app.add_typer(betlog_app, name="betlog")
backtest_app = typer.Typer(no_args_is_help=True, help="Point-in-time backtests (never touch live logs).")
app.add_typer(backtest_app, name="backtest")


def _con():
    return db.connect(config.load().db_path)


def _refresh_feed(con, push: bool = False) -> None:
    """Regenerate data/feed/lab.json (validated against schemas/lab-feed.v1.json); optionally push it with
    scripts/push_feed.sh. Never fails the caller's job: problems go to stderr and the previous valid file is kept."""
    import subprocess

    from bk_lab import feed

    try:
        feed.write(con)
    except Exception as e:  # noqa: BLE001 - reported, previous feed kept
        typer.echo(f"FEED NOT UPDATED: {e}", err=True)
        return
    if push:
        r = subprocess.run(["bash", str(config.ROOT / "scripts" / "push_feed.sh")], capture_output=True, text=True,
                           timeout=90, check=False)
        typer.echo((r.stdout or r.stderr).strip(), err=True)


@app.callback()
def _main(verbose: bool = typer.Option(False, "-v", "--verbose")):
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@app.command("adapters")
def list_adapters():
    """List registered ingest adapters and their leagues."""
    for name in adapters():
        typer.echo(f"{name}: {', '.join(get_adapter(name).leagues)}")


@app.command("snapshot")
def snapshot_cmd(
    source: list[str] = typer.Option(None, "--source", "-s", help="Adapter(s); default: all in config."),
    league: list[str] = typer.Option(None, "--league", "-l", help="League(s); default: config per source."),
):
    """Fetch prices from configured sources and append them to odds_snapshots."""
    cfg = config.load()
    plan = {s: lgs for s, lgs in cfg.snapshot.items() if not source or s in source}
    if league:
        plan = {s: [lg for lg in league if lg in get_adapter(s).leagues] for s in (source or plan)}
    con = _con()
    results = snapshot.run(con, plan)
    for r in results:
        status = "ok " if r.ok else "ERR"
        typer.echo(f"{status} {r.source:10s} {r.league:12s} rows={r.n_rows:5d} {r.seconds:5.1f}s"
                   + (f"  {r.error}" if r.error else ""))
    _refresh_feed(con)
    if not any(r.ok for r in results):
        raise typer.Exit(1)


@app.command("events")
def events_cmd(league: str = "nba", date: str = typer.Option(None, help="YYYY-MM-DD (default today)")):
    """Refresh schedule/results from ESPN for a league and date."""
    d = dt.date.fromisoformat(date) if date else None
    evs, rows = get_adapter("espn").fetch_both(league, d)
    con = _con()
    db.upsert_events(con, evs)
    db.insert_prices(con, rows)
    for e in evs:
        score = f"{e.away_score:g}-{e.home_score:g}" if e.home_score is not None else ""
        typer.echo(f"{e.start_time:%Y-%m-%d %H:%M}Z  {e.away} @ {e.home}  [{e.state}] {score}  {e.event_key}")


def _fmt_line(market: str, line) -> str:
    if line is None:
        return ""
    return f" {line:+g}" if market == "spread" else f" {line:g}"


@app.command("fair")
def fair_cmd(
    query: str = typer.Argument(..., help="Event key, or team fragments like 'DEN~PHI' / 'arsenal'"),
    league: str = typer.Option(None, "--league", "-l"),
    props: bool = typer.Option(False, "--props", help="Include player props."),
    as_json: bool = typer.Option(False, "--json"),
):
    """Fair (no-vig consensus) lines for an event, and retail prices vs fair. All numbers are ESTIMATES."""
    import json

    from bk_lab.fair import report

    con = _con()
    keys = report.find_events(con, query, league)
    if not keys:
        typer.echo("no upcoming event matches (run `bk snapshot` first?)")
        raise typer.Exit(1)
    views = [report.event_view(con, k, props=props) for k in keys]
    if as_json:
        typer.echo(json.dumps(views, indent=1, default=str))
        return
    for v in views:
        typer.echo(f"== {v['event_key']}  (as of {v['as_of'][:19]}Z; fair lines are estimates)")
        for f in v["fair"]:
            who = f" {f['participant']}" if f["participant"] else ""
            sels = "  ".join(f"{s}{_fmt_line(f['market'], d['line'])} {d['fair_prob']:.3f} ({d['fair_american']:+d})"
                             for s, d in f["selections"].items())
            src = ",".join(f"{b['book']}:{b['weight']:g}" for b in f["books"])
            adj = f"  [{'; '.join(f['adjustments'])}]" if f["adjustments"] else ""
            typer.echo(f"  {f['period']:4s} {f['market']}{who}: {sels}   <- {src}{adj}")
        if v["retail_vs_fair"]:
            typer.echo("  retail vs fair:")
            for d in v["retail_vs_fair"]:
                ln = "" if d["line"] is None else f" {d['line']:g}"
                flag = "  <== +EV" if d["edge"] > 0.02 else ""
                typer.echo(f"    {d['market']} {d['selection']}{ln} @ {d['book_american']:+d}: fair {d['fair_prob']:.3f}"
                           f" edge {d['edge']:+.1%} ({d['fair_basis']}){flag}")


@app.command("close")
def close_cmd():
    """Close-capture job (run every 5 min): snapshot imminent games, store closes, grade + settle."""
    from bk_lab.clv import jobs

    con = _con()
    res = jobs.close_job(con, config.load().snapshot)
    _refresh_feed(con)
    typer.echo(f"snapshotted={res['snapshotted']} closes={len(res['closes'])} events "
               f"linked={res['linked']} graded={res['graded']} settled={res['settled']}")


@app.command("report")
def report_cmd(out: Path = typer.Option(None, help="Output dir (default data/reports)")):
    """Write the nightly CLV/results report (markdown + JSON) and print the markdown."""
    from bk_lab.clv import report

    cfg = config.load()
    con = _con()
    try:
        from bk_lab.backtest import summary

        summary.refresh(cfg.db_path.parent / "results" / "backtest_clv.json")  # offline, cached data only
    except Exception as e:  # noqa: BLE001 - feed keeps the previous cached backtest rows
        typer.echo(f"backtest CLV summary not refreshed: {e}", err=True)
    md, js = report.write(con, out or cfg.db_path.parent / "reports")
    _refresh_feed(con)
    typer.echo(md.read_text())
    typer.echo(f"written: {md} {js}")


def _import_book_inbox(con) -> tuple[int, list[str]]:
    """Pull every configured sportsbook board ([books.*] in config/lab.toml; default: the retail file inbox)."""
    import json

    from bk_lab.books import loader

    cfg = config.load()
    n, errors = 0, []
    log_path = cfg.db_path.parent / "logs" / "book_inbox.jsonl"
    now = dt.datetime.now(dt.UTC)
    for name, book in loader.load_books(cfg).items():
        rows = book.fetch_board(None)
        n += db.insert_prices(con, rows)
        errors += [f"[{name}] {e}" for e in getattr(book, "errors", [])]
        cov = getattr(book, "coverage", None)
        if cov is None:
            continue
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a") as f:
            f.write(json.dumps({"at": now.isoformat(timespec="seconds"), "book": name, "files": cov,
                                "imported_rows": len(rows)}) + "\n")
        stale = [c["file"] for c in cov if c.get("status") == "stale"]
        typer.echo(f"book {name}: {len(cov)} file(s), {len(rows)} rows imported"
                   + (f", STALE (not imported): {', '.join(stale)}" if stale else ""), err=True)
    return n, errors


@app.command("book-import")
def book_import_cmd():
    """Import sportsbook prices from the configured book adapters (default: CSV/JSON files the operator drops in
    data/inbox/retail/; format in docs/book-inbox.md)."""
    n, errs = _import_book_inbox(_con())
    typer.echo(f"imported {n} retail price rows")
    for e in errs[:20]:
        typer.echo(f"  {e}")


@app.command("scan")
def scan_cmd(as_json: bool = typer.Option(False, "--json"),
             scheduled: bool = typer.Option(False, "--scheduled",
                                            help="job mode: paper-log + refresh feed only; no alerts, no push")):
    """Scan retail prices vs fair; paper-log every edge (plus near-edges and held picks); print new (capped) alerts
    for the operator."""
    import json
    from dataclasses import asdict

    from bk_lab.scan import edges

    cfg = config.load()
    con = _con()
    _import_book_inbox(con)
    stats: dict = {}
    flags, watch = edges.scan_tiers(con, cfg, stats=stats)
    new = edges.record(con, flags, cfg, alert=not scheduled)
    pilot = stats.pop("pilot", [])
    pilot_new = edges.record_pilot(con, pilot, cfg, alert=not scheduled)  # own strategy + tag; full cohort -> watch
    edges.record_watch(con, watch)
    _refresh_feed(con, push=not scheduled)
    cov = " ".join(f"{lg}:{g}={v[1]}/{v[0]}" for lg, gs in sorted(stats["by_league"].items())
                   for g, v in sorted(gs.items()))
    summary = (f"scan: {len(flags)} edges, {len(watch)} watch; retail prices matched/fresh {stats['book_matched']}/"
               f"{stats['book_fresh']} [{cov}]"
               + (f"; held at watch {' '.join(f'{k}={v}' for k, v in sorted(stats['holds'].items()))}"
                  if stats.get("holds") else "")
               + (f"; pilot {cfg.kalshi_pilot.tag} {len(pilot)}" if pilot else ""))
    if scheduled:
        typer.echo(f"{dt.datetime.now(dt.UTC):%FT%TZ} {summary} (scheduled: no alerts)")
        return
    if as_json:
        typer.echo(json.dumps({"n_flags": len(flags), "n_watch": len(watch), "coverage": stats,
                               "alerts": [asdict(f) for f in new],
                               "pilot": {"tag": cfg.kalshi_pilot.tag, "n_flags": len(pilot),
                                         "alerts": [asdict(f) for f in pilot_new]}}, indent=1, default=str))
    else:
        typer.echo(edges.to_markdown(new, len(flags)))
        if pilot:
            typer.echo(edges.to_markdown(pilot_new, len(pilot), f"Kalshi-exact pilot alerts [{cfg.kalshi_pilot.tag}]",
                                         f"; flat ${cfg.kalshi_pilot.stake:g}, exchange fair, no sharp-book price"))
        typer.echo(summary)
        typer.echo(f"watchlist: {len(watch)} near-edges and held picks (from {cfg.scan.watch_min_edge:.0%} EV; reasons"
                   " above) paper-logged as edge_watch; never alerted")


def _parse_leg(con, spec: str, league: str | None):
    """Leg spec forms:
       'p=0.42 description'                      supplied fair prob
       'odds=-150/+130 description'              sharp two-way prices; first side is the leg (power devig)
       '<teams> <market> <selection> [line] [participant...]'   priced from the fair engine
    """
    from bk_lab.fair import devig, engine, report
    from bk_lab.scan.boost import Leg

    spec = spec.strip()
    if spec.startswith("p="):
        p, _, desc = spec[2:].partition(" ")
        return Leg(desc or spec, float(p), "supplied")
    if spec.startswith("odds="):
        prices, _, desc = spec[5:].partition(" ")
        decs = [betlog.parse_price(x)[0] for x in prices.split("/")]
        return Leg(desc or spec, devig.power(decs)[0], f"devig power {prices}")
    parts = spec.split()
    if len(parts) < 3:
        raise typer.BadParameter(f"can't parse leg {spec!r}")
    query, market, sel, rest = parts[0], parts[1], parts[2], parts[3:]
    line = None
    if rest:
        try:
            line = float(rest[0])
            rest = rest[1:]
        except ValueError:
            pass
    participant = engine._norm_player(" ".join(rest)) if rest else None
    keys = report.find_events(con, query, league)
    if len(keys) != 1:
        raise typer.BadParameter(f"leg {spec!r}: {len(keys)} events match {query!r}")
    lines = engine.fair_lines(con, keys[0])
    lg = keys[0].split(":")[0]
    from bk_lab import teams as _teams

    sel_c = sel.lower() if sel.lower() in ("over", "under", "draw") else _teams.canon(lg, sel)
    hit = engine.fair_at_ex(lines, market, "game", sel_c, line, participant)
    if not hit:
        raise typer.BadParameter(f"leg {spec!r}: no fair line found")
    p, how, used = hit
    return Leg(spec, p, f"consensus {engine.quality_of(used)} ({how})", event_key=keys[0])


@app.command("boost")
def boost_cmd(
    odds_: str = typer.Option(..., "--odds", help="retail price of the whole bet BEFORE the boost (+250 or 3.5)"),
    boost: float = typer.Option(..., "--boost", help="Boost percent, e.g. 30 for 30%"),
    leg: list[str] = typer.Option(..., "--leg", help="Leg spec (repeatable); see _parse_leg"),
    max_stake: float = typer.Option(None, "--max-stake", help="Boost's max wager"),
    league: str = typer.Option(None, "--league", "-l"),
    same_game: bool = typer.Option(None, "--same-game/--independent"),
    name: str = typer.Option(None, "--name", help="Boost name as retail shows it (for the Lab feed)"),
    as_json: bool = typer.Option(False, "--json"),
):
    """Price a profit boost / boosted parlay against fair lines. ESTIMATE; never places anything."""
    import json
    from dataclasses import asdict

    from bk_lab.scan import boost as bst

    cfg = config.load()
    con = _con()
    legs = [_parse_leg(con, s, league) for s in leg]
    dec, _ = betlog.parse_price(odds_)
    ev = bst.evaluate(dec, boost / 100 if boost > 1 else boost, legs, max_stake, same_game,
                      cfg.sizing.bankroll, cfg.sizing.kelly_fraction, cfg.sizing.min_stake,
                      cfg.sizing.max_stake)
    if 0 < ev.ev_independent < cfg.scan.boost_min_edge:
        ev.notes.append(f"EV is under the {cfg.scan.boost_min_edge:.2%} boost bar: pass (not published to the feed)")
    con.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                [f"boost_{dt.datetime.now(dt.UTC).timestamp():.0f}", dt.datetime.now(dt.UTC), "boost",
                 legs[0].event_key, ev.ev_independent, json.dumps(asdict(ev) | {"name": name}, default=str)])
    typer.echo(json.dumps(asdict(ev), indent=1, default=str) if as_json else bst.to_markdown(ev))
    _refresh_feed(con)


@app.command("backfill-start-times")
def backfill_start_times_cmd():
    """Fill paper_trades.start_time for rows logged before the column existed (from stored snapshots; NULLs only)."""
    typer.echo(f"start_time filled on {db.backfill_start_times(_con())} paper trades")


@app.command("boxscores")
def boxscores_cmd(since: str = typer.Option(..., help="YYYY-MM-DD"), until: str = typer.Option(None)):
    """Backfill NBA box scores from ESPN summaries (cached; polite 1 req/s)."""
    from bk_lab.ingest import espn_box

    n = espn_box.backfill(_con(), dt.date.fromisoformat(since), dt.date.fromisoformat(until) if until else None)
    typer.echo(f"loaded {n} new games")


@app.command("injuries")
def injuries_cmd(as_json: bool = typer.Option(False, "--json")):
    """Injury poll (run every 15 min on game days): latest NBA report + operator notes -> changes -> teammate prop
    alerts; update the repricing-latency log; settle props."""
    import json

    from bk_lab.ingest import nba_injuries
    from bk_lab.models import injury

    cfg = config.load()
    con = _con()
    _import_book_inbox(con)
    changes = nba_injuries.fetch_latest(con) + nba_injuries.import_notes(con)
    alerts = injury.process_changes(con, changes, cfg)
    lat = injury.log_latency(con)
    injury.settle_props(con, "paper_trades")
    _refresh_feed(con)
    if as_json:
        typer.echo(json.dumps({"changes": changes, "alerts": alerts, "latency_rows": lat}, indent=1, default=str))
    else:
        typer.echo(f"{len(changes)} status changes; latency rows updated: {lat}")
        typer.echo(injury.to_markdown(alerts))


@app.command("redistribute")
def redistribute_cmd(team: str, player: str, direction: str = "out", date: str = typer.Option(None)):
    """Teammate minutes/stat projections if PLAYER is out (or returns). ESTIMATES."""
    from bk_lab import teams as _teams
    from bk_lab.models.redistribution import redistribute

    d = dt.date.fromisoformat(date) if date else dt.date.today()
    projs = redistribute(_con(), _teams.canon("nba", team), player, d, direction)
    if not projs:
        typer.echo("no data (run `bk boxscores` first, or check the names)")
    for p in projs:
        dl = p.delta
        typer.echo(f"{p.player:24s} n_wo={p.n_without:2d}  Δmin {dl['min']:+5.1f}  Δpts {dl['pts']:+5.1f}  "
                   f"Δreb {dl['reb']:+4.1f}  Δast {dl['ast']:+4.1f}  -> pts {p.projection['pts']:5.1f} "
                   f"(sd {p.sd['pts']:.1f}) {'; '.join(p.notes)}")


@backtest_app.command("replay")
def backtest_replay(start: str = typer.Option(..., help="ISO UTC"), end: str = typer.Option(..., help="ISO UTC"),
                    min_edge: float = typer.Option(None), max_decimal: float = typer.Option(None)):
    """Replay the edge scanner over stored snapshots in [start, end] and grade by CLV."""
    import json

    from bk_lab.backtest import replay
    from bk_lab.ingest.base import parse_ts

    cfg = config.load()
    if min_edge is not None:
        cfg.scan.min_edge = min_edge
    if max_decimal is not None:
        cfg.scan.max_decimal = max_decimal
    out = replay.run(_con(), cfg, parse_ts(start), parse_ts(end))
    typer.echo(json.dumps(out, indent=1, default=str))


@backtest_app.command("retail")
def backtest_retail(offline: bool = False):
    """Soccer: retail-vs-Pinnacle rule on football-data.co.uk (see docs/research/backtest-retail-vs-sharp.md)."""
    import runpy
    import sys

    sys.argv = ["backtest_retail"] + (["--offline"] if offline else [])
    runpy.run_path(str(config.ROOT / "scripts" / "backtest_retail.py"), run_name="__main__")


@backtest_app.command("injury")
def backtest_injury(min_mpg: float = 28.0):
    """Out-of-sample check of the redistribution model on this season's real absences."""
    from bk_lab.backtest import injury_eval

    rows = injury_eval.evaluate(_con(), min_mpg=min_mpg)
    for stat, d in (("min", 0), ("min", 3), ("pts", 0), ("pts", 1.5)):
        s = injury_eval.summarize(rows, stat, d)
        typer.echo(f"{stat} |Δ|>={d}: " + ", ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}"
                                                  for k, v in s.items()))


@app.command("dashboard")
def dashboard_cmd(out: Path = typer.Option(None, help="Output dir (default data/reports)")):
    """Write the local HTML dashboard (CLV by strategy, health, alerts, injury latency)."""
    from bk_lab.clv import dashboard

    p = dashboard.write(_con(), out or config.load().db_path.parent / "reports")
    typer.echo(f"written: {p}")


@app.command("feed")
def feed_cmd(check: Path = typer.Option(None, help="Validate this JSON file against the schema instead")):
    """Regenerate data/feed/lab.json now (or validate a file with --check)."""
    import json

    from bk_lab import feed

    if check:
        errs = feed.validate(json.loads(check.read_text()))
        typer.echo("valid" if not errs else "\n".join(errs))
        raise typer.Exit(1 if errs else 0)
    p = feed.write(_con())
    doc = json.loads(p.read_text())
    typer.echo(f"written {p} ({p.stat().st_size} bytes): " + ", ".join(
        f"{k}={len(doc.get(k, []))}" for k in ("suggestions", "boosts", "injuries", "clv", "notes")))


@app.command("x-ingest")
def x_ingest_cmd(hours: float = typer.Option(48.0, help="Re-match posts from the last N hours")):
    """X news study (research only, no alerts): ingest data/x_inbox/*.jsonl, match posts to players, the official
    injury report and subsequent price moves (lead minutes, cents)."""
    from bk_lab.models import x_signal

    con = _con()
    n, errs = x_signal.ingest(con)
    since = dt.datetime.now(dt.UTC) - dt.timedelta(hours=hours)
    m = x_signal.parse_posts(con, since)
    e = x_signal.measure_moves(con, since)
    typer.echo(f"x posts ingested={n} mentions={m} market rows={e}")
    for err in errs[:20]:
        typer.echo(f"  {err}")


@app.command("x-plan")
def x_plan_cmd(games: int = typer.Option(10, help="Games on the slate"),
               teams: str = typer.Option(None, help="Comma-separated team codes playing today (for exact queries)")):
    """X read-budget plan for a game day with batched search queries (config/x_sources.toml [budget])."""
    import json

    from bk_lab.models import x_signal

    playing = [t.strip().upper() for t in teams.split(",")] if teams else None
    typer.echo(json.dumps(x_signal.budget_plan(len(playing) // 2 if playing else games, playing_teams=playing),
                          indent=1))


@app.command("x-candidates")
def x_candidates_cmd(top: int = 20, out: Path = typer.Option(None, help="Write markdown here")):
    """Rank this season's absence/return news events by pre-game Kalshi move; print X backfill search requests."""
    from bk_lab.backtest import x_backtest
    from bk_lab.models import x_signal

    con = _con()
    reqs = x_backtest.requests(x_backtest.rank_by_kalshi(x_backtest.candidates(con)), x_signal.load_sources(), top)
    md = x_backtest.requests_markdown(reqs)
    if out:
        out.write_text(md)
        typer.echo(f"written {out}")
    else:
        typer.echo(md)


@app.command("x-backtest")
def x_backtest_cmd():
    """Historical X study: ingest data/x_inbox/backfill/*.jsonl, then lead vs archived official reports and
    Kalshi 1-minute reaction. Research only."""
    import json

    from bk_lab.backtest import x_backtest
    from bk_lab.models import x_signal

    con = _con()
    n, errs = x_signal.ingest(con, config.load().db_path.parent / "x_inbox" / "backfill", prefix="backfill/")
    res = x_backtest.run(con)
    typer.echo(f"backfill posts ingested={n}; {res}")
    for e in errs[:20]:
        typer.echo(f"  {e}")
    typer.echo(json.dumps({"overall": x_backtest.summarize(con), "per_game": x_backtest.per_game(con)}, indent=1,
                          default=str))


@app.command("x-report")
def x_report_cmd():
    """Headline numbers of the X news study so far (medians, with n). ESTIMATES."""
    import json

    from bk_lab.models import x_signal

    typer.echo(json.dumps(x_signal.summarize(_con()), indent=1, default=str))


@app.command("stats")
def stats():
    """Row counts and freshness per source/league."""
    con = _con()
    q = """SELECT source, league, count(*) n, count(DISTINCT event_key) events, max(ts) last_ts
           FROM odds_snapshots GROUP BY 1,2 ORDER BY 1,2"""
    for row in con.execute(q).fetchall():
        typer.echo(f"{row[0]:10s} {row[1]:12s} rows={row[2]:7d} events={row[3]:4d} last={row[4]}")
    for t in ("events", "bet_log", "snapshot_runs"):
        typer.echo(f"{t}: {con.execute(f'SELECT count(*) FROM {t}').fetchone()[0]}")
    ps = config.load().db_path.parent / "feed" / "push_status.json"
    if ps.exists():
        import json

        st = json.loads(ps.read_text())
        typer.echo(f"feed push: {'OK' if st.get('ok') else '!!! FAILED'} at {st.get('at')} "
                   f"(code {st.get('code')}): {st.get('message')}")
    fails = con.execute("""SELECT source, league, error, ts FROM snapshot_runs WHERE NOT ok
                           ORDER BY ts DESC LIMIT 5""").fetchall()
    for f in fails:
        typer.echo(f"recent failure: {f[0]}/{f[1]} at {f[3]}: {f[2]}")


@betlog_app.command("import")
def betlog_import(path: Path):
    """Import a bet-history CSV (e.g. one the operator drops in data/inbox/)."""
    rep = betlog.import_csv(_con(), path)
    typer.echo(f"inserted={rep.inserted} skipped_existing={rep.skipped_existing} errors={len(rep.errors)}")
    if rep.unmapped_columns:
        typer.echo(f"unmapped columns (kept in notes): {', '.join(rep.unmapped_columns)}")
    for e in rep.errors[:20]:
        typer.echo(f"  {e}")


@betlog_app.command("show")
def betlog_show(limit: int = 20):
    """Show recent bets and a settled-P&L summary."""
    con = _con()
    rows = con.execute("""SELECT placed_at, event, selection, price_american, stake, result, pnl
                          FROM bet_log ORDER BY placed_at DESC NULLS LAST LIMIT ?""", [limit]).fetchall()
    for r in rows:
        typer.echo(" | ".join("" if v is None else str(v) for v in r))
    s = con.execute("""SELECT count(*), sum(stake), sum(pnl) FROM bet_log
                       WHERE result IN ('win','loss','push','void')""").fetchone()
    typer.echo(f"settled bets={s[0]} staked={s[1] or 0:.2f} pnl={s[2] or 0:.2f}  (P&L is secondary to CLV)")


if __name__ == "__main__":
    app()
