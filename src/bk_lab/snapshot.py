"""Snapshot job: run configured adapters, write normalized rows, log each run. One failing source never
stops the others."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from bk_lab import db
from bk_lab.ingest import get_adapter

log = logging.getLogger(__name__)


@dataclass
class RunResult:
    source: str
    league: str
    n_rows: int
    ok: bool
    error: str | None
    seconds: float


def run(con, plan: dict[str, list[str]], adapter_factory=get_adapter) -> list[RunResult]:
    results: list[RunResult] = []
    for source, leagues in plan.items():
        try:
            adapter = adapter_factory(source)
        except Exception as e:  # noqa: BLE001 - unknown adapter etc.; recorded per league
            for lg in leagues:
                err = f"adapter init: {type(e).__name__}: {e}"[:500]
                db.log_run(con, source, lg, 0, False, err, 0.0)
                results.append(RunResult(source, lg, 0, False, err, 0.0))
            continue
        for league in leagues:
            t0 = time.monotonic()
            n, ok, err = 0, True, None
            try:
                if league not in adapter.leagues:
                    raise KeyError(f"{source} does not support league {league!r}")
                if source == "espn" and hasattr(adapter, "fetch_both"):
                    events, rows = adapter.fetch_both(league)
                    db.upsert_events(con, events)
                else:
                    rows = adapter.fetch(league)
                n = db.insert_prices(con, rows)
            except Exception as e:  # noqa: BLE001 - logged and recorded per source
                ok, err = False, f"{type(e).__name__}: {e}"[:500]
                log.warning("snapshot %s/%s failed: %s", source, league, err)
            secs = time.monotonic() - t0
            db.log_run(con, source, league, n, ok, err, secs)
            results.append(RunResult(source, league, n, ok, err, secs))
    return results
