"""NBA player box scores from ESPN's public game summary (stats.nba.com and cdn.nba.com refuse automated clients
from here, and we don't work around blocks).

  GET https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={id}
Summaries of finished games never change, so each is fetched once and cached on disk (data/cache/espn_box/).
`player_games` feeds the minutes/usage redistribution model and prop settlement (DNP -> void).
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from bk_lab import config, teams
from bk_lab.ingest.base import ET, parse_ts
from bk_lab.ingest.http import PoliteClient

SUMMARY = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary"
SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"

DDL = """CREATE TABLE IF NOT EXISTS player_games (
    game_id VARCHAR, game_date DATE, start_time TIMESTAMPTZ, team_code VARCHAR, opp_code VARCHAR, home BOOLEAN,
    player_id VARCHAR, player VARCHAR, starter BOOLEAN, dnp BOOLEAN, dnp_reason VARCHAR,
    min DOUBLE, pts DOUBLE, reb DOUBLE, ast DOUBLE, fg3m DOUBLE, fga DOUBLE, fta DOUBLE, tov DOUBLE,
    stl DOUBLE, blk DOUBLE, PRIMARY KEY (game_id, player_id))"""


def _made(x: str) -> tuple[float, float]:
    try:
        m, a = x.split("-")
        return float(m), float(a)
    except (ValueError, AttributeError):
        return 0.0, 0.0


def _f(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def parse_summary(game_id: str, data: dict) -> list[tuple]:
    comp = (data.get("header", {}).get("competitions") or [{}])[0]
    start = parse_ts(comp.get("date"))
    gd = start.astimezone(ET).date() if start else None
    home_abbr = {c["team"]["abbreviation"]: c.get("homeAway") == "home" for c in comp.get("competitors", [])}
    out = []
    teams_ = data.get("boxscore", {}).get("players", [])
    codes = [teams.canon("nba", t["team"].get("abbreviation", "")) for t in teams_]
    for i, t in enumerate(teams_):
        code = codes[i]
        opp = codes[1 - i] if len(codes) == 2 else None
        for block in t.get("statistics", [])[:1]:
            labels = block.get("labels", [])
            for a in block.get("athletes", []):
                ath = a.get("athlete", {})
                st = dict(zip(labels, a.get("stats", []), strict=False))
                fg3m, _ = _made(st.get("3PT", ""))
                _, fga = _made(st.get("FG", ""))
                _, fta = _made(st.get("FT", ""))
                dnp = bool(a.get("didNotPlay")) or not a.get("stats")
                out.append((game_id, gd, start, code, opp, home_abbr.get(t["team"].get("abbreviation")),
                            str(ath.get("id")), ath.get("displayName"), bool(a.get("starter")), dnp,
                            a.get("reason") if dnp else None, _f(st.get("MIN")), _f(st.get("PTS")),
                            _f(st.get("REB")), _f(st.get("AST")), fg3m, fga, fta, _f(st.get("TO")),
                            _f(st.get("STL")), _f(st.get("BLK"))))
    return out


def finished_game_ids(client: PoliteClient, day: dt.date) -> list[str]:
    data = client.get_json(SCOREBOARD, params={"dates": day.strftime("%Y%m%d")})
    return [e["id"] for e in data.get("events", []) if e.get("status", {}).get("type", {}).get("state") == "post"]


def backfill(con, since: dt.date, until: dt.date | None = None, client: PoliteClient | None = None,
             cache_dir: Path | None = None) -> int:
    """Load box scores for finished games in [since, until]. Cached; safe to re-run."""
    con.execute(DDL)
    client = client or PoliteClient(min_interval=1.0)
    cache_dir = cache_dir or config.load().db_path.parent / "cache" / "espn_box"
    cache_dir.mkdir(parents=True, exist_ok=True)
    until = until or dt.datetime.now(ET).date()
    have = {r[0] for r in con.execute("SELECT DISTINCT game_id FROM player_games").fetchall()}
    n = 0
    day = since
    while day <= until:
        for gid in finished_game_ids(client, day):
            if gid in have:
                continue
            f = cache_dir / f"{gid}.json"
            if f.exists():
                data = json.loads(f.read_text())
            else:
                data = client.get_json(SUMMARY, params={"event": gid})
                f.write_text(json.dumps(data))
            rows = parse_summary(gid, data)
            if rows:
                con.executemany(f"INSERT INTO player_games VALUES ({','.join('?' * 21)}) ON CONFLICT DO NOTHING", rows)
                n += 1
        day += dt.timedelta(days=1)
    return n
