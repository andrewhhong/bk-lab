"""football-data.co.uk historical soccer CSVs: polite cached downloader + parser into a tidy match table.

Source: https://www.football-data.co.uk/ (free; column key at https://www.football-data.co.uk/notes.txt).
Columns we use (Pinnacle = "PS"/"P" prefix; closing odds add a "C"):

  Div, Date (dd/mm/yy or dd/mm/yyyy), HomeTeam, AwayTeam, FTHG, FTAG, FTR (H/D/A)
  PSH/PSD/PSA       Pinnacle 1X2 "pre-closing" odds (collected some time before kick-off; we call it *opening*,
                    but strictly it's an earlier snapshot, not the true market open)
  PSCH/PSCD/PSCA    Pinnacle closing 1X2
  P>2.5 / P<2.5     Pinnacle pre-closing over/under 2.5 goals
  PC>2.5 / PC<2.5   Pinnacle closing over/under 2.5 goals
  AHCh, PCAHH/PCAHA closing Asian handicap line (home) and Pinnacle closing AH odds

Every file is downloaded at most once and cached under data/cache/football-data/<season>/<league>.csv.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import logging
import math
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from bk_lab.config import ROOT

log = logging.getLogger(__name__)

BASE_URL = "https://www.football-data.co.uk/mmz4281/{season}/{league}.csv"
CACHE_DIR = ROOT / "data" / "cache" / "football-data"
USER_AGENT = "bk-lab-research/0.1 (personal soccer odds calibration study; downloads each file once, cached)"

LEAGUES = {
    "E0": "England Premier League",
    "E1": "England Championship",
    "D1": "Germany Bundesliga",
    "SP1": "Spain La Liga",
    "I1": "Italy Serie A",
    "F1": "France Ligue 1",
}
# Last five completed seasons as of Dec 2026 (the 2026/27 file is still changing, so it's not cached).
SEASONS = ("2122", "2223", "2324", "2425", "2526")

RESULT_INDEX = {"H": 0, "D": 1, "A": 2}


@dataclass(frozen=True)
class Match:
    league: str
    season: str
    date: dt.date
    home: str
    away: str
    home_goals: int
    away_goals: int
    result: str  # H / D / A
    open_1x2: tuple[float, float, float] | None
    close_1x2: tuple[float, float, float] | None
    open_ou25: tuple[float, float] | None  # (over, under)
    close_ou25: tuple[float, float] | None
    close_ah: tuple[float, float, float] | None  # (home line, home odds, away odds)

    @property
    def match_id(self) -> str:
        return f"{self.league}:{self.date.isoformat()}:{self.home}-{self.away}"

    @property
    def result_index(self) -> int:
        """0 home, 1 draw, 2 away: index into the 1X2 odds tuples."""
        return RESULT_INDEX[self.result]

    @property
    def over25(self) -> bool:
        return self.home_goals + self.away_goals > 2

    def ah_outcome(self) -> int | None:
        """0 if the home side covers the closing AH line, 1 if the away side does; None for lines that can
        push or split (integer / quarter lines) so only binary half-goal lines are scored."""
        if self.close_ah is None:
            return None
        line = self.close_ah[0]
        if abs((line * 2) % 2 - 1) > 1e-9:  # not an x.5 line
            return None
        return 0 if self.home_goals + line > self.away_goals else 1


@dataclass
class ParseStats:
    rows: int = 0
    kept: int = 0
    skipped_no_result: int = 0
    missing: Counter = field(default_factory=Counter)  # market -> rows where that market's odds were missing
    invalid: Counter = field(default_factory=Counter)  # market -> rows where odds were present but invalid

    def merge(self, other: ParseStats) -> None:
        self.rows += other.rows
        self.kept += other.kept
        self.skipped_no_result += other.skipped_no_result
        self.missing.update(other.missing)
        self.invalid.update(other.invalid)


# --------------------------------------------------------------------------------------------- download

def cache_path(league: str, season: str, cache_dir: Path = CACHE_DIR) -> Path:
    return Path(cache_dir) / season / f"{league}.csv"


def download(
    league: str,
    season: str,
    cache_dir: Path = CACHE_DIR,
    client: httpx.Client | None = None,
    min_interval: float = 2.0,
    sleep=time.sleep,
) -> Path:
    """Return the cached CSV path, downloading it once if it isn't cached. Never re-downloads."""
    path = cache_path(league, season, cache_dir)
    if path.exists() and path.stat().st_size > 0:
        return path
    url = BASE_URL.format(season=season, league=league)
    own = client is None
    client = client or httpx.Client(timeout=30.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    try:
        delay = 5.0
        for attempt in range(4):
            r = client.get(url, headers={"User-Agent": USER_AGENT})
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == 3:
                    r.raise_for_status()
                log.warning("HTTP %s for %s; backing off %.0fs", r.status_code, url, delay)
                sleep(delay)
                delay *= 2
                continue
            r.raise_for_status()
            break
    finally:
        if own:
            client.close()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(r.content)
    tmp.replace(path)
    log.info("downloaded %s (%d bytes)", url, len(r.content))
    sleep(min_interval)  # be polite before whatever request comes next
    return path


def download_all(
    leagues: Iterable[str] = LEAGUES,
    seasons: Iterable[str] = SEASONS,
    cache_dir: Path = CACHE_DIR,
    **kw,
) -> list[tuple[str, str, Path]]:
    out = []
    seasons = list(seasons)
    for league in leagues:
        for season in seasons:
            try:
                out.append((league, season, download(league, season, cache_dir, **kw)))
            except httpx.HTTPError as e:
                log.warning("skip %s %s: %s", league, season, e)
    return out


# ------------------------------------------------------------------------------------------------ parse

def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _parse_date(s: str) -> dt.date | None:
    s = (s or "").strip()
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _odds(row: dict, cols: tuple[str, ...], market: str, stats: ParseStats) -> tuple[float, ...] | None:
    vals = [(row.get(c) or "").strip() for c in cols]
    if any(v == "" for v in vals):
        stats.missing[market] += 1
        return None
    try:
        nums = tuple(float(v) for v in vals)
    except ValueError:
        stats.invalid[market] += 1
        return None
    if any(not math.isfinite(x) or x <= 1.0 for x in nums) or sum(1 / x for x in nums) < 1.0:
        # decimal odds must be > 1 and a bookmaker market must carry a non-negative margin
        stats.invalid[market] += 1
        return None
    return nums


def parse_csv(text: str, league: str, season: str) -> tuple[list[Match], ParseStats]:
    stats = ParseStats()
    matches: list[Match] = []
    for row in csv.DictReader(io.StringIO(text)):
        if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
            continue  # blank trailing line
        stats.rows += 1
        date = _parse_date(row.get("Date", ""))
        res = (row.get("FTR") or "").strip()
        try:
            hg, ag = int(row.get("FTHG", "")), int(row.get("FTAG", ""))
        except ValueError:
            hg = ag = None
        if date is None or res not in RESULT_INDEX or hg is None or ag is None:
            stats.skipped_no_result += 1
            continue
        ah = None
        line_s = (row.get("AHCh") or "").strip()
        ah_odds = _odds(row, ("PCAHH", "PCAHA"), "close_ah", stats)
        if ah_odds is not None:
            try:
                ah = (float(line_s), *ah_odds)
            except ValueError:
                stats.invalid["close_ah"] += 1
        matches.append(Match(
            league=league,
            season=season,
            date=date,
            home=row.get("HomeTeam", "").strip(),
            away=row.get("AwayTeam", "").strip(),
            home_goals=hg,
            away_goals=ag,
            result=res,
            open_1x2=_odds(row, ("PSH", "PSD", "PSA"), "open_1x2", stats),
            close_1x2=_odds(row, ("PSCH", "PSCD", "PSCA"), "close_1x2", stats),
            open_ou25=_odds(row, ("P>2.5", "P<2.5"), "open_ou25", stats),
            close_ou25=_odds(row, ("PC>2.5", "PC<2.5"), "close_ou25", stats),
            close_ah=ah,
        ))
        stats.kept += 1
    return matches, stats


def load_file(path: Path, league: str, season: str) -> tuple[list[Match], ParseStats]:
    return parse_csv(_decode(Path(path).read_bytes()), league, season)


def load_all(
    leagues: Iterable[str] = LEAGUES,
    seasons: Iterable[str] = SEASONS,
    cache_dir: Path = CACHE_DIR,
    download_missing: bool = True,
    **kw,
) -> tuple[list[Match], ParseStats]:
    """Load (downloading once if needed) and parse every league/season. Returns matches + merged stats."""
    total = ParseStats()
    out: list[Match] = []
    seasons = list(seasons)
    for league in leagues:
        for season in seasons:
            path = cache_path(league, season, cache_dir)
            if not path.exists():
                if not download_missing:
                    continue
                try:
                    path = download(league, season, cache_dir, **kw)
                except httpx.HTTPError as e:
                    log.warning("skip %s %s: %s", league, season, e)
                    continue
            ms, st = load_file(path, league, season)
            out.extend(ms)
            total.merge(st)
    return out, total
