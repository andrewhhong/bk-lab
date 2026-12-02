"""Generic file-inbox sportsbook adapter: CSV / JSON / JSONL files dropped into a folder become OddsRows.

Book-agnostic: which book the prices belong to is configuration (`book = "..."` in [books.<name>]), not code.
Each processed file moves to <inbox>/processed/. Full format: docs/book-inbox.md.

Columns / keys (case-insensitive; aliases in brackets):
  league                        nba, ncaab, nhl, liiga, nbb, epl, ucl, ...                        required
  event [game]                  "AWAY @ HOME" (or give `away` + `home`)                            required
  market [type]                 see MARKETS (moneyline, spread, total, team_total, alt_spread, alt_total,
                                alt_team_total, points, rebounds, ..., shots_on_goal, saves, player_<stat>)  required
  selection [side, pick]        team name/code, over/under, draw                                   required
  odds [price]                  American (-110, +150) or decimal (1.91)                            required
  line [points, handicap]       spread from the selection's side (-7.5) or the total / prop line
  participant [player, team]    player for props, team for team totals
  period                        game (default), 1h, 2h, q1-q4, p1-p3 (aliases like "1st half", "1st period")
  alt [alternate]               true for an alternate line (also implied by an alt_* market)
  start [start_time]            ISO kickoff/tip time; date [ET YYYY-MM-DD] is used when start is absent
  ts                            ISO time the price was seen (default: file mtime)
  source                        optional tag for where the drop came from (default: the adapter's `source`)

Staleness: a file whose newest price (max record ts, else the file's mtime) is older than max_age_min (default
scan.max_book_age_min) when read is stale: it is not imported and moves to <inbox>/stale/. Each fetch records per-file
coverage (rows by league and market group, age, errors) in `self.coverage`; the CLI appends it to
data/logs/book_inbox.jsonl.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import re
import shutil
from pathlib import Path

from bk_lab import config, teams
from bk_lab.betlog import parse_event_teams, parse_price
from bk_lab.books.base import OddsRow
from bk_lab.ingest.base import ET, event_key, parse_ts

SPORT = {"nba": "basketball", "ncaab": "basketball", "nbb": "basketball", "wnba": "basketball",
         "nhl": "hockey", "liiga": "hockey"}

STATS = {"points": "points", "pts": "points", "rebounds": "rebounds", "reb": "rebounds", "assists": "assists",
         "ast": "assists", "threes": "threes", "3pm": "threes", "threes_made": "threes", "3pt": "threes",
         "pra": "pra", "pts_reb_ast": "pra", "pts_reb": "pr", "pts_ast": "pa", "reb_ast": "ra", "steals": "steals",
         "blocks": "blocks", "turnovers": "turnovers", "goals": "goals", "shots_on_goal": "shots_on_goal",
         "sog": "shots_on_goal", "shots": "shots_on_goal", "saves": "saves"}
TEAM_MARKETS = {"moneyline": "moneyline", "ml": "moneyline", "h2h": "moneyline", "1x2": "moneyline",
                "spread": "spread", "handicap": "spread", "run_line": "spread", "puck_line": "spread",
                "total": "total", "over_under": "total", "totals": "total", "team_total": "team_total"}
ALT_MARKETS = {"alt_spread": "spread", "alternate_spread": "spread", "alt_total": "total",
               "alternate_total": "total", "alt_team_total": "team_total", "alternate_team_total": "team_total"}
PERIODS = {"": "game", "game": "game", "full": "game", "full game": "game", "fg": "game", "match": "game",
           "1h": "1h", "h1": "1h", "1st half": "1h", "first half": "1h", "2h": "2h", "h2": "2h", "2nd half": "2h",
           **{f"q{i}": f"q{i}" for i in range(1, 5)}, **{f"{i}q": f"q{i}" for i in range(1, 5)},
           **{f"p{i}": f"p{i}" for i in range(1, 4)}, **{f"{i}p": f"p{i}" for i in range(1, 4)},
           "1st quarter": "q1", "2nd quarter": "q2", "3rd quarter": "q3", "4th quarter": "q4",
           "1st period": "p1", "2nd period": "p2", "3rd period": "p3"}
ALIASES = {"game": "event", "type": "market", "side": "selection", "pick": "selection", "price": "odds",
           "points": "line", "handicap": "line", "player": "participant", "team": "participant",
           "alternate": "alt", "start_time": "start"}
TRUE = {"1", "true", "yes", "y", "t", "alt"}


def normalize_market(raw: str) -> tuple[str, bool]:
    """Return (normalized market, is_alternate)."""
    m = re.sub(r"[\s\-+&/]+", "_", raw.strip().lower()).strip("_")
    if m in TEAM_MARKETS:
        return TEAM_MARKETS[m], False
    if m in ALT_MARKETS:
        return ALT_MARKETS[m], True
    stat = m.removeprefix("player_")
    if stat in STATS:
        return f"player_{STATS[stat]}", False
    if m.startswith("player_"):
        return m, False
    raise ValueError(f"unknown market {raw!r}")


def _norm_keys(raw: dict) -> dict:
    out: dict[str, str] = {}
    for k, v in raw.items():
        key = str(k).strip().lower()
        val = "" if v is None else str(v).strip()
        key = ALIASES.get(key, key)
        if key not in out or not out[key]:  # first non-empty wins (a "points" line vs a "line" column)
            out[key] = val
    return out


def parse_records(records: list[dict], default_ts: dt.datetime, book: str, source: str
                  ) -> tuple[list[OddsRow], list[str]]:
    out, errors = [], []
    for i, raw in enumerate(records, start=1):
        r = _norm_keys(raw)
        try:
            league = r["league"].lower()
            if r.get("event"):
                pair = parse_event_teams(r["event"])
                if not pair:
                    raise ValueError(f"can't parse event {r['event']!r} (use 'AWAY @ HOME')")
                away, home = pair
            elif r.get("away") and r.get("home"):
                away, home = r["away"], r["home"]
            else:
                raise KeyError("event")
            market, is_alt = normalize_market(r["market"])
            is_alt = is_alt or r.get("alt", "").lower() in TRUE
            ts = parse_ts(r["ts"]) if r.get("ts") else default_ts
            start = parse_ts(r["start"]) if r.get("start") else None
            day = (dt.date.fromisoformat(r["date"]) if r.get("date")
                   else start.astimezone(ET).date() if start else ts.astimezone(ET).date())
            dec, _ = parse_price(r["odds"])
            period = PERIODS.get(r.get("period", "").lower())
            if period is None:
                raise ValueError(f"unknown period {r['period']!r}")
            sel_l = r["selection"].strip().lower()
            if sel_l in ("over", "under", "o", "u"):
                selection = {"o": "over", "u": "under"}.get(sel_l, sel_l)
            elif sel_l in ("draw", "tie", "x"):
                selection = "draw"
            elif market in ("moneyline", "spread"):
                selection = teams.canon(league, r["selection"]) or r["selection"]
            else:
                raise ValueError(f"selection {r['selection']!r} must be over/under for {market}")
            participant = r.get("participant") or None
            if market == "team_total":
                if not participant:
                    raise ValueError("team_total needs participant (the team)")
                participant = teams.canon(league, participant) or participant
            elif market.startswith("player_"):
                if not participant:
                    raise ValueError(f"{market} needs participant (the player)")
            else:
                participant = None
            line = float(r["line"]) if r.get("line") not in (None, "") else None
            if market != "moneyline" and line is None:
                raise ValueError(f"{market} needs a line")
            out.append(OddsRow(
                ts=ts, source=source, book=book, sport=SPORT.get(league, "soccer"), league=league,
                event_key=event_key(league, day, away, home), source_event_id=f"{away} @ {home}", start_time=start,
                home=teams.canon(league, home) or home, away=teams.canon(league, away) or away, market=market, period=period,
                selection=selection, participant=participant, line=line if market != "moneyline" else None,
                price_decimal=dec, is_alternate=is_alt, price_kind="current"))
            if r.get("source"):
                out[-1].source = r["source"]
        except (KeyError, ValueError, TypeError) as e:
            errors.append(f"record {i}: {e!r}" if isinstance(e, KeyError) else f"record {i}: {e}")
    return out, errors


def read_file(path: Path) -> list[dict]:
    suf = path.suffix.lower()
    if suf == ".jsonl":
        return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    if suf == ".json":
        data = json.loads(path.read_text())
        return data if isinstance(data, list) else data.get("rows", [])
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def market_group(row: OddsRow) -> str:
    if row.market.startswith("player_"):
        return "props"
    if row.market == "team_total":
        return "team_totals"
    return "alts" if row.is_alternate else "main"


def coverage_of(rows: list[OddsRow]) -> dict[str, dict[str, int]]:
    """{league: {main|alts|team_totals|props: n rows}}"""
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        g = out.setdefault(r.league, {})
        k = market_group(r)
        g[k] = g.get(k, 0) + 1
    return out


class FileInboxBook:
    """SportsbookAdapter over a drop folder. Options: book (required), inbox (path), source (row source tag),
    max_age_min (stale cutoff; default scan.max_book_age_min)."""

    SUFFIXES = (".csv", ".json", ".jsonl")

    def __init__(self, name: str = "file_inbox", book: str = "", inbox: str | Path | None = None,
                 source: str | None = None, max_age_min: float | None = None):
        if not book:
            raise ValueError(f"[books.{name}] needs book = \"<book name>\"")
        cfg = config.load()
        self.name, self.book, self.source = name, book, source or name
        p = Path(inbox) if inbox else cfg.inbox / name
        self.inbox = p if p.is_absolute() else config.ROOT / p
        self.max_age_min = float(max_age_min if max_age_min is not None else cfg.scan.max_book_age_min)
        self.errors: list[str] = []
        self.coverage: list[dict] = []

    def fetch_board(self, leagues: list[str] | None = None, now: dt.datetime | None = None) -> list[OddsRow]:
        """Parse every pending file (all leagues; `leagues` filters what's returned). Fresh files move to
        processed/, stale ones to stale/ (not imported)."""
        now = now or dt.datetime.now(dt.UTC)
        rows: list[OddsRow] = []
        if not self.inbox.exists():
            return rows
        for path in sorted(self.inbox.iterdir()):
            if not path.is_file() or path.suffix.lower() not in self.SUFFIXES:
                continue
            mtime = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.UTC)
            try:
                recs, errs = parse_records(read_file(path), mtime, self.book, self.source)
            except (ValueError, OSError) as e:  # unreadable file: leave it in place for the operator to fix
                self.errors.append(f"{path.name}: unreadable ({e})")
                self.coverage.append({"file": path.name, "status": "unreadable", "error": str(e)[:200]})
                continue
            newest = max((r.ts for r in recs), default=mtime)
            age_min = (now - newest).total_seconds() / 60
            stale = age_min > self.max_age_min
            self.errors += [f"{path.name}: {e}" for e in errs]
            self.coverage.append({
                "file": path.name, "status": "stale" if stale else "imported", "age_min": round(age_min, 1),
                "rows": len(recs), "errors": len(errs), "sources": sorted({r.source for r in recs}),
                "events": len({r.event_key for r in recs}), "by_league": coverage_of(recs)})
            dest = self.inbox / ("stale" if stale else "processed")
            dest.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), dest / path.name)
            if not stale:
                rows += recs
        want = {lg.lower() for lg in leagues} if leagues else None
        return [r for r in rows if want is None or r.league in want]
