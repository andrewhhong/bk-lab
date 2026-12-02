"""Scheduled-job entry points (run by launchd every 5 min / nightly; see scripts/README.md)."""

from __future__ import annotations

import datetime as dt
import logging

from bk_lab import betlog, db, snapshot
from bk_lab.clv import pipeline
from bk_lab.fair import resolve
from bk_lab.ingest import get_adapter
from bk_lab.ingest.base import ET

log = logging.getLogger(__name__)

PRE_START_WINDOW_MIN = 15  # snapshot leagues with a game starting within this window
MIN_RESNAP_MIN = 4  # don't re-snapshot a league more often than this


def close_job(con, plan: dict[str, list[str]], now: dt.datetime | None = None) -> dict:
    """1) fresh snapshot for leagues with imminent starts  2) capture closes for started games
    3) refresh ESPN results for recent games  4) link, grade and settle bets/paper trades."""
    now = now or dt.datetime.now(dt.UTC)
    soon = pipeline.events_starting(con, now, now + dt.timedelta(minutes=PRE_START_WINDOW_MIN))
    leagues = sorted({lg for lg, _, _ in soon})
    snapped = []
    for lg in leagues:
        last = con.execute("SELECT max(ts) FROM snapshot_runs WHERE league=? AND ok", [lg]).fetchone()[0]
        if last and (now - last).total_seconds() < MIN_RESNAP_MIN * 60:
            continue
        sub = {src: [lg] for src, lgs in plan.items() if lg in lgs}
        snapshot.run(con, sub)
        snapped.append(lg)
    closes = pipeline.capture_closes(con, now)
    # results for games started in the last ~36h
    recent = {lg for lg, _, _ in pipeline.events_starting(con, now - dt.timedelta(hours=36), now)}
    espn = get_adapter("espn")
    for lg in sorted(recent & set(espn.leagues)):
        for day in sorted({(now - dt.timedelta(hours=h)).astimezone(ET).date() for h in (0, 24)}):
            try:
                db.upsert_events(con, espn.fetch_events(lg, day))
            except Exception as e:  # noqa: BLE001 - results refresh is best effort; logged
                log.warning("espn results %s %s: %s", lg, day, e)
    for lg in sorted(recent):
        resolve.resolve(con, lg)
    linked = betlog.link_bets(con)
    graded = pipeline.grade(con, "bet_log") + pipeline.grade(con, "paper_trades")
    from bk_lab.models import injury

    settled = (pipeline.settle(con, "bet_log") + pipeline.settle(con, "paper_trades")
               + injury.settle_props(con, "bet_log") + injury.settle_props(con, "paper_trades"))
    return {"snapshotted": snapped, "closes": closes, "linked": linked, "graded": graded, "settled": settled}
