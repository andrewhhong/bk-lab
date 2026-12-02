"""Static local HTML dashboard (data/reports/dashboard.html). Contains betting data, so it stays local."""

from __future__ import annotations

import datetime as dt
import html
from pathlib import Path

from bk_lab.clv import report

CSS = """body{font:14px/1.45 -apple-system,system-ui,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;
color:#1b1f24;background:#fff}h1{font-size:22px}h2{font-size:17px;margin-top:28px;border-bottom:1px solid #ddd}
table{border-collapse:collapse;width:100%;margin:8px 0}th,td{padding:4px 8px;border-bottom:1px solid #eee;
text-align:left;font-variant-numeric:tabular-nums}th{background:#f6f8fa}.pos{color:#1a7f37}.neg{color:#cf222e}
.muted{color:#6e7781}.note{background:#fff8c5;padding:8px 12px;border-radius:6px}
@media (prefers-color-scheme:dark){body{background:#0d1117;color:#e6edf3}th{background:#161b22}
td,th{border-color:#30363d}.note{background:#3b2e00}.muted{color:#8b949e}}"""


def _table(headers: list[str], rows: list[list]) -> str:
    if not rows:
        return '<p class="muted">none yet</p>'
    h = "".join(f"<th>{html.escape(x)}</th>" for x in headers)
    body = ""
    for r in rows:
        cells = []
        for v in r:
            cls = ""
            if isinstance(v, float):
                cls = ' class="pos"' if v > 0 else ' class="neg"' if v < 0 else ""
                v = f"{v:+.2%}" if abs(v) < 5 else f"{v:,.2f}"
            cells.append(f"<td{cls}>{html.escape('' if v is None else str(v))}</td>")
        body += "<tr>" + "".join(cells) + "</tr>"
    return f"<table><tr>{h}</tr>{body}</table>"


def _q(con, sql: str, params=None) -> list:
    try:
        return con.execute(sql, params or []).fetchall()
    except Exception:  # noqa: BLE001 - optional tables may not exist yet
        return []


def build_html(con, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now(dt.UTC)
    rep = report.build(con, now)
    parts = [(f"<h1>bk-lab dashboard</h1><p class='muted'>generated {now:%Y-%m-%d %H:%M} UTC · "
              "every probability is an estimate · the lab never bets</p>"),
             f"<p class='note'>{html.escape(rep['note'])}</p>"]
    for title, key in (("Real bets: CLV by strategy", "bets"), ("Paper trades: every flagged edge", "paper_trades")):
        rows = [[s["strategy"], s["n_headline"], s["n_thin_close_excluded"], s["mean_clv"],
                 None if s["t_clustered"] is None else round(s["t_clustered"], 2),
                 s["beat_close_rate"], s["bets_needed_for_t2"], s["settled"], round(s["pnl"], 2), s["verdict"]]
                for s in rep[key]]
        parts += [f"<h2>{title}</h2>", _table(["strategy", "n", "thin excl.", "mean CLV", "t (clust.)",
                                               "beat close", "n for t≥2", "settled", "P&L $", "verdict"], rows)]
    bt = _q(con, """SELECT run_id, min(flagged_at)::DATE, count(*), avg(clv), count(clv),
                    avg(CASE WHEN clv > 0 THEN 1.0 ELSE 0 END) FILTER (WHERE clv IS NOT NULL)
                    FROM backtest_trades GROUP BY 1 ORDER BY 2 DESC LIMIT 10""")
    parts += ["<h2>Replay backtests (own snapshots)</h2>",
              _table(["run", "from", "flags", "mean CLV", "graded", "beat close"], [list(r) for r in bt])]
    fresh = _q(con, """SELECT source, league, max(ts), count(*) FILTER (WHERE ts > ? - INTERVAL 1 DAY)
                       FROM odds_snapshots GROUP BY 1, 2 ORDER BY 1, 2""", [now])
    fresh_rows = [[s, lg, f"{(now - t).total_seconds() / 60:.0f} min ago", n] for s, lg, t, n in fresh]
    h = rep["health_24h"]
    parts += ["<h2>Data health</h2>",
              (f"<p>snapshot runs 24h: {h['snapshot_runs']} · failures: {h['snapshot_failures']} · "
               f"close events by quality: {html.escape(str(h['close_events_by_quality']))}</p>"),
              _table(["source", "league", "last price", "rows 24h"], fresh_rows)]
    al = _q(con, """SELECT created_at, kind, event_key, edge FROM alerts ORDER BY created_at DESC LIMIT 15""")
    parts += ["<h2>Recent alerts</h2>",
              _table(["time (UTC)", "kind", "event", "edge (est.)"],
                     [[f"{a[0]:%m-%d %H:%M}", a[1], a[2], a[3]] for a in al])]
    lat = _q(con, """SELECT book, count(*), count(latency_min), median(latency_min), median(resolution_min)
                     FROM repricing_latency GROUP BY 1 ORDER BY 1""")
    parts += ["<h2>Injury news → repricing latency</h2>",
              _table(["book", "props tracked", "repriced", "median latency (min)", "median sampling gap (min)"],
                     [list(r) for r in lat])]
    inj = _q(con, """SELECT detected_at, source, team_code, player, old_status, new_status FROM injury_changes
                     ORDER BY detected_at DESC LIMIT 15""")
    parts += ["<h2>Recent injury status changes</h2>",
              _table(["detected", "source", "team", "player", "from", "to"],
                     [[f"{r[0]:%m-%d %H:%M}", *r[1:]] for r in inj])]
    return (f"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
            f"<title>bk-lab dashboard</title><style>{CSS}</style></head><body>{''.join(parts)}</body></html>")


def write(con, out_dir: Path, now: dt.datetime | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "dashboard.html"
    p.write_text(build_html(con, now))
    return p
