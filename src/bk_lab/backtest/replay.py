"""Point-in-time replay of the edge scanner over our own stored snapshots.

At each replay time t (every snapshot timestamp in [start, end], or a fixed grid), the scanner sees only rows with
ts <= t (fair.engine.latest_rows enforces it) and only events not yet started at t. The first flag per
(event, market, period, participant, selection, line) is kept, as you'd bet a given line once. Flags go to
`backtest_trades` under a run_id; closes are captured as of `end`, then the trades are graded with the same CLV
code as live paper trades. This is how a parameter change (min_edge, odds cap, quality filter) gets judged on
history before it goes live.
"""

from __future__ import annotations

import copy
import datetime as dt
import uuid

from bk_lab.clv import pipeline, report
from bk_lab.config import Config
from bk_lab.scan import edges

DDL = """CREATE TABLE IF NOT EXISTS backtest_trades (
    run_id VARCHAR, trade_id VARCHAR, flagged_at TIMESTAMPTZ, strategy VARCHAR, league VARCHAR, event_key VARCHAR,
    market VARCHAR, period VARCHAR, participant VARCHAR, selection_code VARCHAR, line DOUBLE, book VARCHAR,
    price_taken DOUBLE, fair_prob_at_bet DOUBLE, fair_source VARCHAR, edge DOUBLE, stake DOUBLE, bet_id VARCHAR,
    close_fair_prob DOUBLE, clv DOUBLE, clv_pp DOUBLE, close_quality VARCHAR, close_basis VARCHAR,
    result VARCHAR DEFAULT 'pending', pnl DOUBLE, notes VARCHAR, PRIMARY KEY (trade_id))"""
# same bookkeeping columns as paper_trades (db.MIGRATIONS), so a replay can judge the de-vig rule too
MIGRATIONS = [f"ALTER TABLE backtest_trades ADD COLUMN IF NOT EXISTS {c}" for c in (
    "start_time TIMESTAMPTZ", "ev_mult DOUBLE", "ev_power DOUBLE", "ev_shin DOUBLE")]


def replay_times(con, start: dt.datetime, end: dt.datetime) -> list[dt.datetime]:
    return [r[0] for r in con.execute(
        "SELECT DISTINCT ts FROM odds_snapshots WHERE ts BETWEEN ? AND ? AND book='retail' ORDER BY ts",
        [start, end]).fetchall()]


def run(con, cfg: Config, start: dt.datetime, end: dt.datetime, times: list[dt.datetime] | None = None,
        strategy: str = "edge_scan", run_id: str | None = None, grade: bool = True) -> dict:
    con.execute(DDL)
    for m in MIGRATIONS:
        con.execute(m)
    run_id = run_id or f"bt_{uuid.uuid4().hex[:8]}"
    cfg = copy.deepcopy(cfg)
    seen: set[tuple] = set()
    n = 0
    for t in times or replay_times(con, start, end):
        for f in edges.scan(con, cfg, t):
            k = (f.event_key, f.market, f.period, f.participant, f.selection, f.line)
            if k in seen:
                continue
            seen.add(k)
            con.execute(
                """INSERT INTO backtest_trades (run_id, trade_id, flagged_at, strategy, league, event_key, market,
                       period, participant, selection_code, line, book, price_taken, fair_prob_at_bet, fair_source,
                       edge, stake, notes, start_time, ev_mult, ev_power, ev_shin)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [run_id, f"{run_id}:{f.trade_id}", t, strategy, f.league, f.event_key, f.market, f.period,
                 f.participant, f.selection, f.line, "retail", f.book_decimal, f.fair_prob,
                 f"consensus[{','.join(f.fair_books)}] {f.fair_basis}", f.edge, f.stake,
                 f"quality={f.fair_quality}", f.start_time, f.ev_mult, f.ev_power, f.ev_shin])
            n += 1
    out = {"run_id": run_id, "flags": n}
    if grade:
        pipeline.capture_closes(con, end, lookback_h=(end - start).total_seconds() / 3600 + 6)
        out["graded"] = pipeline.grade(con, "backtest_trades")
        out["settled"] = pipeline.settle(con, "backtest_trades")
        stats = [s for s in report.strategy_stats_where(con, "backtest_trades", "run_id = ?", [run_id])]
        out["stats"] = stats
    return out
