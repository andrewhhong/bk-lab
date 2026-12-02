"""Backtest CLV rows for the Lab feed, cached in data/results/backtest_clv.json.

Computed offline from already-cached data (never downloads during feed generation):
  - edge_scan (soccer historical): the retail-vs-Pinnacle rule at >= 2% edge on football-data.co.uk
    (docs/research/backtest-retail-vs-sharp.md: CLV +1.35%, n = 726). Series = monthly mean CLV (by match month).
Replay backtests on our own snapshots (backtest_trades) are read live from the DB by feed.py.
Refreshed by `bk report` (nightly) and `bk backtest retail`.
"""

from __future__ import annotations

import datetime as dt
import json
import statistics
from collections import defaultdict
from pathlib import Path

from bk_lab import config
from bk_lab.backtest import football_data as fd
from bk_lab.clv import core

MIN_EDGE = 0.02


def _path() -> Path:
    return config.load().db_path.parent / "results" / "backtest_clv.json"


def _match_date(s: str) -> dt.date | None:
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def row_from_opps(strategy: str, opps: list, source: str) -> dict | None:
    if not opps:
        return None
    s = core.summarize([o.clv for o in opps], [o.match + o.date for o in opps])
    by_month: dict[dt.date, list[float]] = defaultdict(list)
    for o in opps:
        d = _match_date(o.date)
        if d:
            by_month[d.replace(day=1)].append(o.clv)
    series = [{"date": m.isoformat(), "avgClvPct": round(statistics.fmean(v) * 100, 2), "n": len(v)}
              for m, v in sorted(by_month.items())]
    row = {"strategy": strategy, "kind": "backtest", "n": s.n, "avgClvPct": round(s.mean * 100, 2),
           "beatClosePct": round(s.beat_rate * 100, 1), "series": series[-120:], "source": source}
    if s.ci95:
        row["ciLowPct"], row["ciHighPct"] = (round(x * 100, 2) for x in s.ci95)
    return row


def soccer_edge_scan_row() -> dict | None:
    from bk_lab.backtest import retail_vs_sharp as rvs

    have = [fd.cache_path(lg, s) for lg in fd.LEAGUES for s in fd.SEASONS]
    if not any(p.exists() for p in have):
        return None
    opps = rvs.load(min_edge=MIN_EDGE, offline=True)
    return row_from_opps("edge_scan", opps, "football-data.co.uk soccer, retail vs Pinnacle no-vig, edge >= 2%")


def refresh(path: Path | None = None) -> list[dict]:
    path = path or _path()
    rows = [r for r in (soccer_edge_scan_row(),) if r]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"computed_at": dt.datetime.now(dt.UTC).isoformat(), "rows": rows}, indent=1))
    return rows


def load(path: Path | None = None) -> tuple[list[dict], dt.datetime | None]:
    path = path or _path()
    if not path.exists():
        return [], None
    d = json.loads(path.read_text())
    return d.get("rows", []), dt.datetime.fromisoformat(d["computed_at"]) if d.get("computed_at") else None
