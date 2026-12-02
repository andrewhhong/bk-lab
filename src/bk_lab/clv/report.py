"""Nightly CLV/results report (markdown + JSON) for the operator. Every claim carries n and a t-stat."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from bk_lab.clv import core

_SQL = """
SELECT coalesce(strategy, '{default}') strategy, event_key, clv, close_quality, result, stake, pnl
FROM {table} WHERE clv IS NOT NULL AND ({where})
"""


def strategy_stats(con, table: str) -> list[dict]:
    return strategy_stats_where(con, table, "TRUE", [])


def strategy_stats_where(con, table: str, where: str, params: list) -> list[dict]:
    default = "manual" if table == "bet_log" else "unknown"
    rows = con.execute(_SQL.format(table=table, default=default, where=where), params).fetchall()
    by: dict[str, list] = {}
    for r in rows:
        by.setdefault(r[0], []).append(r)
    out = []
    for strat, rs in sorted(by.items()):
        head = [r for r in rs if r[3] in ("sharp", "exchange")]
        s = core.summarize([r[2] for r in head], [r[1] for r in head])
        settled = [r for r in rs if r[4] in ("win", "loss", "push", "void") and r[6] is not None]
        staked = sum(r[5] or 0 for r in settled)
        out.append({
            "strategy": strat, "n_graded": len(rs), "n_headline": s.n, "n_thin_close_excluded": len(rs) - len(head),
            "n_events": s.n_events, "mean_clv": s.mean, "sd": s.sd, "t": s.t, "t_clustered": s.t_clustered,
            "beat_close_rate": s.beat_rate, "ci95": s.ci95, "bets_needed_for_t2": s.n_needed_t2,
            "verdict": s.verdict(),
            "settled": len(settled), "staked": staked, "pnl": sum(r[6] for r in settled),
            "expected_pnl_from_clv": sum((r[5] or 0) * r[2] for r in settled),
        })
    return out


def health(con, since: dt.datetime) -> dict:
    runs = con.execute("""SELECT count(*), count(*) FILTER (WHERE NOT ok) FROM snapshot_runs WHERE ts >= ?""",
                       [since]).fetchone()
    errs = con.execute("""SELECT source, league, count(*), any_value(error) FROM snapshot_runs
                          WHERE ts >= ? AND NOT ok GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 10""", [since]).fetchall()
    closes = con.execute("""SELECT quality, count(DISTINCT event_key) FROM closes WHERE captured_at >= ?
                            GROUP BY 1""", [since]).fetchall()
    return {"snapshot_runs": runs[0], "snapshot_failures": runs[1],
            "failures": [{"source": e[0], "league": e[1], "n": e[2], "example": e[3]} for e in errs],
            "close_events_by_quality": dict(closes)}


def _fmt(x, pct=False, nd=2):
    if x is None:
        return "–"
    return f"{x:+.{nd}%}" if pct else f"{x:.{nd}f}"


def build(con, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(dt.UTC)
    return {"generated_at": now.isoformat(), "bets": strategy_stats(con, "bet_log"),
            "paper_trades": strategy_stats(con, "paper_trades"), "health_24h": health(con, now - dt.timedelta(days=1)),
            "note": "CLV vs no-vig consensus close (estimate). Headline excludes 'thin' closes. "
                    "Target: mean CLV > 0 with t >= 2 after ~300 bets per strategy; P&L secondary until 1,000+."}


def to_markdown(rep: dict) -> str:
    lines = [f"# bk-lab nightly report: {rep['generated_at'][:16]}Z", "", f"_{rep['note']}_", ""]
    for title, key in (("Real bets (bet log)", "bets"), ("Paper trades (every flagged edge)", "paper_trades")):
        lines += [f"## {title}", ""]
        if not rep[key]:
            lines += ["No graded rows yet.", ""]
            continue
        lines += [("| strategy | n (headline) | events | mean CLV | t (clustered) | beat close | 95% CI | "
                   "n for t≥2 | settled | P&L | expected P&L | verdict |"),
                  "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for s in rep[key]:
            ci = f"{_fmt(s['ci95'][0], True)} … {_fmt(s['ci95'][1], True)}" if s["ci95"] else "–"
            t = s["t_clustered"] if s["t_clustered"] is not None else s["t"]
            lines.append(f"| {s['strategy']} | {s['n_headline']} (+{s['n_thin_close_excluded']} thin) | {s['n_events']} | "
                         f"{_fmt(s['mean_clv'], True)} | {_fmt(t)} | {_fmt(s['beat_close_rate'], True, 0)} | {ci} | "
                         f"{s['bets_needed_for_t2'] or '–'} | {s['settled']} | {s['pnl']:+.2f} | "
                         f"{s['expected_pnl_from_clv']:+.2f} | {s['verdict']} |")
        lines.append("")
    h = rep["health_24h"]
    lines += ["## Data health (24h)", "",
              f"- snapshot runs: {h['snapshot_runs']}, failures: {h['snapshot_failures']}",
              f"- events with closes captured: {h['close_events_by_quality'] or 'none'}"]
    lines += [f"- failing: {f['source']}/{f['league']} ×{f['n']}: {f['example']}" for f in h["failures"]]
    return "\n".join(lines) + "\n"


def write(con, out_dir: Path, now: dt.datetime | None = None) -> tuple[Path, Path]:
    rep = build(con, now)
    out_dir.mkdir(parents=True, exist_ok=True)
    day = rep["generated_at"][:10]
    md, js = out_dir / f"{day}.md", out_dir / f"{day}.json"
    md.write_text(to_markdown(rep))
    js.write_text(json.dumps(rep, indent=1, default=str))
    return md, js
