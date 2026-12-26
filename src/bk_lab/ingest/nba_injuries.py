"""Official NBA injury report PDFs (public, unauthenticated) + operator-supplied beat-writer notes.

URL: https://ak-static.cms.nba.com/referee/injury/Injury-Report_YYYY-MM-DD_hh_mmAM.pdf (ET; every 15 min since
2025-12-22; a not-yet-published slot returns 403). See docs/research/props-and-injury-latency.md.
Parsing is positional: column x-ranges come from each page's header row (pdfplumber words), rows are grouped by
y-position, game/matchup/team carry forward, and wrapped reasons attach to the nearest player row.
Status changes between consecutive reports go to `injury_changes`; the M5 alerts and latency log key off those.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from bk_lab import config, teams
from bk_lab.ingest.base import ET
from bk_lab.ingest.http import USER_AGENT

log = logging.getLogger(__name__)

URL = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{d}_{hh}_{mm}{ap}.pdf"
COLS = ["game_date", "game_time", "matchup", "team", "player", "status", "reason"]
HEADER_WORDS = {"Game": None, "Matchup": "matchup", "Team": "team", "Player": "player", "Current": "status",
                "Reason": "reason"}
STATUSES = {"Out", "Doubtful", "Questionable", "Probable", "Available"}
LEAGUE = "nba"  # injury_changes.team_code is an NBA code; other leagues reuse the same three letters
IN_DOUBT = {"Out", "Doubtful", "Questionable"}

DDL = """
CREATE TABLE IF NOT EXISTS injury_reports (
    report_ts TIMESTAMPTZ, game_date DATE, game_time VARCHAR, matchup VARCHAR, team VARCHAR, team_code VARCHAR,
    player VARCHAR, status VARCHAR, reason VARCHAR, fetched_at TIMESTAMPTZ,
    PRIMARY KEY (report_ts, team_code, player));
CREATE TABLE IF NOT EXISTS injury_changes (
    change_id VARCHAR PRIMARY KEY, detected_at TIMESTAMPTZ, source VARCHAR, game_date DATE, matchup VARCHAR,
    team_code VARCHAR, player VARCHAR, old_status VARCHAR, new_status VARCHAR, reason VARCHAR, note VARCHAR);
"""


@dataclass
class InjuryRow:
    game_date: dt.date | None
    game_time: str
    matchup: str
    team: str
    team_code: str
    player: str
    status: str
    reason: str


def flip_name(last_first: str) -> str:
    """'Holmes II, DaRon' -> 'DaRon Holmes II'; 'Braun, Christian' -> 'Christian Braun'."""
    if "," not in last_first:
        return last_first.strip()
    last, first = last_first.split(",", 1)
    return f"{first.strip()} {last.strip()}"


def report_url(ts_et: dt.datetime) -> str:
    h12 = ts_et.hour % 12 or 12
    return URL.format(d=ts_et.date().isoformat(), hh=f"{h12:02d}", mm=f"{ts_et.minute:02d}",
                      ap="AM" if ts_et.hour < 12 else "PM")


def candidate_slots(now: dt.datetime, n: int = 8) -> list[dt.datetime]:
    """Most recent 15-minute ET slots, newest first."""
    t = now.astimezone(ET).replace(second=0, microsecond=0)
    t = t.replace(minute=t.minute - t.minute % 15)
    return [t - dt.timedelta(minutes=15 * i) for i in range(n)]


def parse_pdf(data: bytes) -> tuple[dt.datetime | None, list[InjuryRow]]:
    import pdfplumber

    rows: list[InjuryRow] = []
    report_ts = None
    carry = {"game_date": "", "game_time": "", "matchup": "", "team": ""}
    bounds: list[tuple[str, float]] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            words = page.extract_words(x_tolerance=1.2)
            if report_ts is None:
                m = re.search(r"Injury Report: (\d{2}/\d{2}/\d{2}) (\d{1,2}:\d{2}) (AM|PM)",
                              " ".join(w["text"] for w in words[:8]))
                if m:
                    report_ts = dt.datetime.strptime(" ".join(m.groups()), "%m/%d/%y %I:%M %p").replace(tzinfo=ET)
            hdr = [w for w in words if w["text"] in HEADER_WORDS]
            if hdr:  # header repeats on some pages only; otherwise reuse the previous page's columns
                htop = min(w["top"] for w in hdr)
                games = sorted(w["x0"] for w in hdr if w["text"] == "Game" and abs(w["top"] - htop) < 3)
                xs = {"game_date": games[0] if games else 0, "game_time": games[1] if len(games) > 1 else 100}
                for w in hdr:
                    key = HEADER_WORDS[w["text"]]
                    if key and abs(w["top"] - htop) < 3:
                        xs[key] = w["x0"]
                bounds = sorted(xs.items(), key=lambda kv: kv[1])
            elif bounds:
                title = next((w for w in words if w["text"] == "Injury"), None)
                htop = title["top"] if title else -10  # skip only the page title line
            else:
                continue

            def col(x0: float, bounds=bounds) -> str:
                c = bounds[0][0]
                for name, bx in bounds:
                    if x0 >= bx - 3:
                        c = name
                return c

            lines: dict[int, dict[str, list[str]]] = {}
            footer_tops = [w["top"] for w in words if w["text"].startswith("Page")]
            for w in words:
                if w["top"] <= htop + 3 or any(abs(w["top"] - ft) < 3 for ft in footer_tops):
                    continue
                y = round(w["top"] / 3)
                key = next((k for k in (y - 1, y, y + 1) if k in lines), y)
                lines.setdefault(key, {}).setdefault(col(w["x0"]), []).append(w["text"])
            ordered = [(y, {k: " ".join(v) for k, v in cells.items()}) for y, cells in sorted(lines.items())]
            pending_reason: list[str] = []
            last_row: InjuryRow | None = None
            for _y, cells in ordered:
                for k in carry:
                    if cells.get(k):
                        carry[k] = cells[k]
                player = cells.get("player", "")
                status = cells.get("status", "")
                if player and status in STATUSES:
                    reason = cells.get("reason", "")
                    if not reason and pending_reason:
                        reason = " ".join(pending_reason)
                    pending_reason = []
                    try:
                        gd = dt.datetime.strptime(carry["game_date"], "%m/%d/%Y").date()
                    except ValueError:
                        gd = None
                    last_row = InjuryRow(gd, carry["game_time"], carry["matchup"], carry["team"],
                                         teams.canon("nba", carry["team"]), flip_name(player), status,
                                         reason.replace(" - ", "-"))
                    rows.append(last_row)
                elif cells.get("reason") and not player and "NOT YET SUBMITTED" not in " ".join(cells.values()):
                    frag = cells["reason"]
                    if last_row is not None and pending_reason == [] and last_row.reason and not status:
                        pending_reason = [frag]  # likely the first half of the next row's wrapped reason
                    elif last_row is not None and not pending_reason:
                        pending_reason = [frag]
                    if last_row is not None and pending_reason and _looks_like_tail(frag) and last_row.reason:
                        last_row.reason = f"{last_row.reason} {frag}"
                        pending_reason = []
    return report_ts, rows


def _looks_like_tail(frag: str) -> bool:
    """A wrapped tail fragment ('Tendinopathy', 'Arthroscopy') doesn't start with the category prefix."""
    return not re.match(r"^(Injury/Illness|G League|Personal|Suspension|Not With Team|Health|League)", frag)


def store_report(con, report_ts: dt.datetime, rows: list[InjuryRow], fetched_at: dt.datetime) -> list[dict]:
    """Insert a report and return status changes vs the previous report (also stored in injury_changes)."""
    con.execute(DDL)
    if con.execute("SELECT 1 FROM injury_reports WHERE report_ts=? LIMIT 1", [report_ts]).fetchone():
        return []
    prev_ts = con.execute("SELECT max(report_ts) FROM injury_reports WHERE report_ts < ?", [report_ts]).fetchone()[0]
    prev = {}
    if prev_ts:
        prev = {(r[0], r[1], r[2]): r[3] for r in con.execute(
            "SELECT game_date, team_code, player, status FROM injury_reports WHERE report_ts=?", [prev_ts]).fetchall()}
    for r in rows:
        con.execute("INSERT INTO injury_reports VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                    [report_ts, r.game_date, r.game_time, r.matchup, r.team, r.team_code, r.player, r.status,
                     r.reason, fetched_at])
    if not prev_ts:
        return []  # first report seen: baseline, no "changes"
    changes = []
    seen = set()
    for r in rows:
        k = (r.game_date, r.team_code, r.player)
        seen.add(k)
        old = prev.get(k)
        if old != r.status:
            changes.append(_change(con, report_ts, "nba_report", r.game_date, r.matchup, r.team_code, r.player,
                                   old, r.status, r.reason, ""))
    teams_now = {(r.game_date, r.team_code) for r in rows}
    for (gd, tc, pl), old in prev.items():
        if (gd, tc, pl) not in seen and (gd, tc) in teams_now:  # dropped off a submitted team's list
            changes.append(_change(con, report_ts, "nba_report", gd, "", tc, pl, old, "Removed", "", ""))
    return changes


def _change(con, ts, source, gd, matchup, team, player, old, new, reason, note) -> dict:
    cid = f"{source}:{ts.isoformat()}:{team}:{player}"
    con.execute("INSERT INTO injury_changes VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                [cid, ts, source, gd, matchup, team, player, old, new, reason, note])
    return {"change_id": cid, "detected_at": ts, "source": source, "game_date": gd, "team_code": team,
            "player": player, "old_status": old, "new_status": new, "reason": reason}


def is_material(old: str | None, new: str | None) -> bool:
    """A status change that moves prop prices: the player was, or now is, Out / Doubtful / Questionable. Shuffles
    among Probable / Available / not listed are not."""
    return old != new and (old in IN_DOUBT or new in IN_DOUBT)


def recent_news(con, now: dt.datetime, window_min: float) -> list[tuple[str, dt.date | None, dt.datetime]]:
    """(team_code, game_date, detected_at) for every material status change detected in (now - window_min, now]:
    report changes that pass is_material, and every beat-writer note (a note carries no previous status).
    game_date is None for a note: import_notes stores the ET day the note was written, not a game's date, so a
    late-evening note about tomorrow's game would never match that game. None means the team's next game(s).
    Point-in-time: nothing detected after `now` is returned. Empty when no injury job has run yet (no table)."""
    if window_min <= 0 or not con.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_name = 'injury_changes'").fetchone():
        return []
    rows = con.execute(
        """SELECT team_code, game_date, detected_at, old_status, new_status, source FROM injury_changes
           WHERE detected_at > ? AND detected_at <= ? AND team_code IS NOT NULL""",
        [now - dt.timedelta(minutes=window_min), now]).fetchall()
    out = []
    for team, day, at, old, new, source in rows:
        note = (source or "").startswith("note:")
        if note or is_material(old, new):
            out.append((team, None if note else day, at))
    return out


def fetch_latest(con, client=None, now: dt.datetime | None = None, cache_dir: Path | None = None) -> list[dict]:
    """Fetch the newest published report not yet stored; returns detected changes."""
    import httpx

    now = now or dt.datetime.now(dt.UTC)
    cache_dir = cache_dir or config.load().db_path.parent / "cache" / "injury"
    cache_dir.mkdir(parents=True, exist_ok=True)
    con.execute(DDL)
    get = client or (lambda url: httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=30))
    for slot in candidate_slots(now):
        if con.execute("SELECT 1 FROM injury_reports WHERE report_ts=? LIMIT 1", [slot]).fetchone():
            return []  # newest available slot already stored
        url = report_url(slot)
        r = get(url)
        if r.status_code in (403, 404):
            continue
        r.raise_for_status()
        (cache_dir / url.rsplit("/", 1)[-1]).write_bytes(r.content)
        report_ts, rows = parse_pdf(r.content)
        return store_report(con, report_ts or slot, rows, now)
    return []


# ---------------------------------------------------------------- beat-writer notes (operator inbox)

def import_notes(con, inbox: Path | None = None) -> list[dict]:
    """data/inbox/notes/*.csv|json with ts, team, player, status, [source, note]. Recorded as injury changes."""
    con.execute(DDL)
    inbox = inbox or config.load().inbox / "notes"
    out = []
    if not inbox.exists():
        return out
    for path in sorted(inbox.glob("*")):
        if path.suffix.lower() not in (".csv", ".json"):
            continue
        if path.suffix.lower() == ".json":
            recs = json.loads(path.read_text())
        else:
            with open(path, newline="", encoding="utf-8-sig") as fh:
                recs = list(csv.DictReader(fh))
        for raw in recs:
            r = {k.strip().lower(): (v or "").strip() for k, v in raw.items()}
            from bk_lab.ingest.base import parse_ts

            ts = parse_ts(r.get("ts")) or dt.datetime.now(dt.UTC)
            out.append(_change(con, ts, f"note:{r.get('source') or 'pm'}", ts.astimezone(ET).date(), "",
                               teams.canon("nba", r["team"]), r["player"], None, r.get("status", "").title(),
                               "", r.get("note", "")))
        (inbox / "processed").mkdir(exist_ok=True)
        shutil.move(str(path), inbox / "processed" / path.name)
    return out
