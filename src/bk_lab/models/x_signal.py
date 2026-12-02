"""X (Twitter) injury/lineup news signal: does credible X news land before retail reprices, by how much?

Research instrument only (no alerting). The operator reads X and drops posts as JSONL into data/x_inbox/
({id, author, created_at, text, url} per line; optional seen_at = when the operator read it, to measure read lag). Pipeline:
  ingest    -> x_posts (dedupe by id; post time from the snowflake id, which encodes creation time to the ms;
               created_at is kept and cross-checked). Only authors in config/x_sources.toml (or the shipped config/x_sources.example.toml) are "credible".
  parse     -> x_mentions: players named in the post (season roster from box scores + injury reports) and the
               status stated in the same sentence (out / doubtful / questionable / probable / available / starting).
  link      -> nearest official injury-report change for that player (lead vs the official report, in minutes;
               positive = X first) and whether the last report before the post already said the same thing
               ("already_known": then the post isn't news).
  moves     -> x_signal_events: for each affected market (the player's props, top teammates' props, the game's
               ML/spread/total) at each book we snapshot (retail via ESPN/operator drops, Pinnacle, Kalshi, Polymarket):
               price just before the post, first line/price move after it, lead in minutes and cents moved.
               Because we only observe snapshots, the move time is bracketed:
                 lead_min_lo = last unchanged sample after the post - post time (the move came after this)
                 lead_min_hi = first changed sample - post time            (and before this)
All numbers are ESTIMATES with resolution equal to our sampling cadence (reported per row).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import json
import re
import shutil
import statistics
import tomllib
from dataclasses import dataclass
from pathlib import Path

from bk_lab import config, odds
from bk_lab.ingest.base import ET, parse_ts
from bk_lab.names import norm_player

TWITTER_EPOCH_MS = 1288834974657
_LOCAL_SOURCES = config.ROOT / "config" / "x_sources.toml"  # your own list (gitignored); copy the example to start
SOURCES_PATH = _LOCAL_SOURCES if _LOCAL_SOURCES.exists() else config.ROOT / "config" / "x_sources.example.toml"

DDL = """
CREATE TABLE IF NOT EXISTS x_posts (
    id VARCHAR PRIMARY KEY, author VARCHAR, created_at TIMESTAMPTZ, snowflake_at TIMESTAMPTZ, posted_at TIMESTAMPTZ,
    text VARCHAR, url VARCHAR, credible BOOLEAN, tier VARCHAR, team_code VARCHAR, source_file VARCHAR,
    ingested_at TIMESTAMPTZ, seen_at TIMESTAMPTZ);
ALTER TABLE x_posts ADD COLUMN IF NOT EXISTS seen_at TIMESTAMPTZ;
CREATE TABLE IF NOT EXISTS x_mentions (
    mention_id VARCHAR PRIMARY KEY, post_id VARCHAR, player VARCHAR, team_code VARCHAR, status VARCHAR,
    sentence VARCHAR, official_change_id VARCHAR, official_ts TIMESTAMPTZ, official_status VARCHAR,
    lead_vs_official_min DOUBLE, already_known BOOLEAN, prior_report_status VARCHAR);
CREATE TABLE IF NOT EXISTS x_signal_events (
    mention_id VARCHAR, post_id VARCHAR, posted_at TIMESTAMPTZ, author VARCHAR, tier VARCHAR, player VARCHAR,
    status VARCHAR, role VARCHAR, book VARCHAR, event_key VARCHAR, market VARCHAR, participant VARCHAR,
    selection VARCHAR, line_before DOUBLE, price_before DOUBLE, ts_before TIMESTAMPTZ, last_unchanged_ts TIMESTAMPTZ,
    move_ts TIMESTAMPTZ, line_after DOUBLE, price_after DOUBLE, lead_min_lo DOUBLE, lead_min_hi DOUBLE,
    cents DOUBLE, line_delta DOUBLE, resolution_min DOUBLE, observed_until TIMESTAMPTZ,
    PRIMARY KEY (mention_id, book, market, participant, selection));
"""

# Order matters: the first matching pattern wins (specific phrases before generic ones). Patterns run on
# normalised text (lowercase, no apostrophes/punctuation), e.g. "won't" -> "wont", "game-time" -> "game time".
STATUS_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("out", re.compile(r"\b(downgraded to out|ruled out|listed (as )?out|wont play|will not play|will miss|miss (at least|the)|is out|"
                       r"are out|will be out|remain(s)? out|out (tonight|vs|against|again)|"
                       r"out for (tonight|the|todays|game|rest|at least|several|\d+)|sidelined|inactive|"
                       r"not playing|unavailable|not available|dnp|out with)\b", re.IGNORECASE)),
    ("doubtful", re.compile(r"\b(downgraded to doubtful|doubtful)\b", re.IGNORECASE)),
    ("available", re.compile(r"\b(upgraded to available|will play|is available|available (to play|tonight)|"
                             r"cleared to play|will return|returns tonight|back in the lineup|is playing|"
                             r"active tonight|probable|good to go|off the (\w+ )?injury report|will make his)\b", re.IGNORECASE)),
    ("questionable", re.compile(r"\b(questionable|game time decision|gtd|day to day)\b", re.IGNORECASE)),
    ("starting", re.compile(r"\b(will start|starting lineup|starts tonight|to start|in the starting|will be starting)\b",
                            re.IGNORECASE)),
]
OUT_LIKE = {"out", "doubtful"}
OFFICIAL_MAP = {"Out": "out", "Doubtful": "doubtful", "Questionable": "questionable", "Probable": "available",
                "Available": "available", "Removed": "available"}


def snowflake_time(post_id: str) -> dt.datetime | None:
    try:
        ms = (int(post_id) >> 22) + TWITTER_EPOCH_MS
    except (TypeError, ValueError):
        return None
    return dt.datetime.fromtimestamp(ms / 1000, dt.UTC)


def american_cents(a_before: float, a_after: float) -> float:
    """Distance in 'cents' between two American prices (-110 -> -130 = 20; +105 -> -105 = 10)."""
    if (a_before >= 100) == (a_after >= 100):
        return abs(a_after - a_before)
    return (abs(a_before) - 100) + (abs(a_after) - 100)


# ---------------------------------------------------------------- sources

@dataclass
class Source:
    handle: str
    tier: str  # national | official | beat | secondary
    team: str | None
    rank: int
    verified: bool  # confirmed on X by the operator
    confidence: str = "low"  # evidence confidence (high|medium|low)
    poll: bool = True  # False = credible if it posts, but left out of polling queries (e.g. abandoned X account)


def load_sources(path: Path | None = None) -> dict[str, Source]:
    """Enabled credible sources from config/x_sources.toml, keyed by lowercase handle."""
    path = path or SOURCES_PATH
    if not path.exists():
        return {}
    d = tomllib.loads(path.read_text())
    out: dict[str, Source] = {}
    for i, n in enumerate(d.get("national", []), start=1):
        if not n.get("enabled", True):
            continue
        h = n["handle"].lstrip("@")
        out[h.lower()] = Source(h, "national", None, n.get("rank", i), bool(n.get("confirmed", False)),
                                n.get("confidence", "low"))
    for team, t in d.get("teams", {}).items():
        for tier in ("official", "beat", "secondary"):
            h = (t.get(tier) or "").lstrip("@")
            if h:
                out[h.lower()] = Source(h, tier, team, 100, bool(t.get("confirmed", False)),
                                        t.get(f"{tier}_confidence", "low"), bool(t.get(f"{tier}_x_active", True)))
    return out


def poll_handles(sources: dict[str, Source], teams: list[str] | None = None, national: bool = True) -> list[str]:
    """Handles to put in search queries: polled sources only, national first (by rank), then the given teams."""
    nat = sorted((s for s in sources.values() if s.tier == "national" and s.poll), key=lambda s: s.rank)
    tm = [s for s in sources.values() if s.team and s.poll and (teams is None or s.team in teams)]
    return ([s.handle for s in nat] if national else []) + [s.handle for s in sorted(tm, key=lambda s: (s.team, s.tier))]


def search_queries(handles: list[str], max_chars: int = 480, suffix: str = "") -> list[str]:
    """Pack handles into as few `from:a OR from:b ...` search strings as fit in max_chars (incl. suffix)."""
    out, cur = [], []
    for h in handles:
        trial = " OR ".join(f"from:{x}" for x in [*cur, h]) + (f" {suffix}" if suffix else "")
        if cur and len(trial) > max_chars:
            out.append(" OR ".join(f"from:{x}" for x in cur) + (f" {suffix}" if suffix else ""))
            cur = [h]
        else:
            cur.append(h)
    if cur:
        out.append(" OR ".join(f"from:{x}" for x in cur) + (f" {suffix}" if suffix else ""))
    return out


def budget_plan(n_games: int, path: Path | None = None, playing_teams: list[str] | None = None) -> dict:
    """Game-day read plan with batched search reads (1 read = 1 search query returning <= posts_per_read posts).

    national query : all enabled insiders, every national_every_min in the evening window, sparser midday
    team queries   : beat + official handles of the teams playing today, packed into <= max_query_chars queries,
                     polled every team_every_min from (first tip - lead) to (last tip + 15 min), plus the
                     game-day-report sweep (11:00-14:00 ET) every 15 min
    overflow       : a read that returns a full page (posts_per_read) is re-read with since_id; budgeted as a %
    The rest of the 1,000/day goes to historical backfill."""
    path = path or SOURCES_PATH
    d = tomllib.loads(path.read_text())
    b = d["budget"]
    src = load_sources(path)
    nat = poll_handles(src, [], national=True)
    playing = playing_teams or sorted(d.get("teams", {}))[: 2 * n_games]
    team_handles = poll_handles(src, playing, national=False)
    nat_q = search_queries(nat, b["max_query_chars"])
    team_q = search_queries(team_handles, b["max_query_chars"]) if n_games else []
    eve_min = b["evening_window_min"]
    national_reads = len(nat_q) * (eve_min // b["national_every_min"] + b["midday_window_min"] // b["midday_every_min"])
    team_reads = len(team_q) * (b["team_window_min"] // b["team_every_min"] + 180 // 15)
    overflow = round((national_reads + team_reads) * b["overflow_pct"] / 100)
    live_total = national_reads + team_reads + overflow
    return {"games": n_games, "national_queries": len(nat_q), "team_queries": len(team_q),
            "team_handles": len(team_handles), "national_reads": national_reads, "team_reads": team_reads,
            "overflow_reads": overflow, "live_total": live_total, "budget_per_day": b["reads_per_day"],
            "left_for_backfill": b["reads_per_day"] - live_total, "fits": live_total <= b["reads_per_day"],
            "peak_reads_per_min": round(len(nat_q) / b["national_every_min"] + len(team_q) / b["team_every_min"], 2),
            "budget_per_min": b["reads_per_min"], "queries": {"national": nat_q, "teams": team_q}}


# ---------------------------------------------------------------- ingest

def ingest(con, inbox: Path | None = None, sources: dict[str, Source] | None = None,
           prefix: str = "") -> tuple[int, list[str]]:
    """Load <inbox>/*.jsonl into x_posts; processed files move to processed/. Returns (new posts, errors).
    prefix tags source_file (e.g. "backfill/" for historical posts from data/x_inbox/backfill/)."""
    con.execute(DDL)
    inbox = inbox or config.load().db_path.parent / "x_inbox"
    sources = load_sources() if sources is None else sources
    n, errors = 0, []
    if not inbox.exists():
        return 0, errors
    for path in sorted(inbox.glob("*.jsonl")):
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                p = json.loads(line)
                pid, author, text = str(p["id"]), str(p["author"]).lstrip("@"), p["text"]
            except (ValueError, KeyError, TypeError) as e:
                errors.append(f"{path.name}:{i}: {e}")
                continue
            created = parse_ts(p.get("created_at")) if p.get("created_at") else None
            snow = snowflake_time(pid)
            posted = snow or created
            if posted is None:
                errors.append(f"{path.name}:{i}: no usable timestamp")
                continue
            if created and snow and abs((created - snow).total_seconds()) > 120:
                errors.append(f"{path.name}:{i}: created_at differs from id time by "
                              f"{(created - snow).total_seconds():.0f}s; using id time")
            src = sources.get(author.lower())
            seen = parse_ts(p["seen_at"]) if p.get("seen_at") else None  # optional: when the operator read it
            res = con.execute(
                """INSERT INTO x_posts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING id""",
                [pid, author, created, snow, posted, text, p.get("url"), src is not None,
                 src.tier if src else None, src.team if src else None, prefix + path.name, dt.datetime.now(dt.UTC),
                 seen]).fetchall()
            n += len(res)
        (inbox / "processed").mkdir(exist_ok=True)
        shutil.move(str(path), inbox / "processed" / path.name)
    return n, errors


# ---------------------------------------------------------------- parse

def roster(con, as_of: dt.date) -> dict[str, tuple[str, str]]:
    """norm name -> (display name, team code) from this season's box scores and injury reports (latest team wins)."""
    _ensure_source_tables(con)
    out: dict[str, tuple[str, str, dt.date]] = {}
    queries = (
        "SELECT player, team_code, max(game_date) d FROM player_games WHERE game_date <= ? GROUP BY 1, 2",
        ("SELECT player, team_code, max(CAST(report_ts AS DATE)) d FROM injury_reports "
         "WHERE CAST(report_ts AS DATE) <= ? GROUP BY 1, 2"),
    )
    for src_sql in queries:
        for name, team, d in con.execute(src_sql, [as_of]).fetchall():
            k = norm_player(name)
            if k and (k not in out or d >= out[k][2]):
                out[k] = (name, team, d)
    return {k: (v[0], v[1]) for k, v in out.items()}


def _ensure_source_tables(con) -> None:
    """Box-score and injury-report tables (idempotent DDL), so a fresh DB parses without errors."""
    from bk_lab.ingest import espn_box, nba_injuries

    con.execute(espn_box.DDL)
    con.execute(nba_injuries.DDL)


def classify(sentence: str) -> str | None:
    t = norm_player(sentence) or ""
    for status, pat in STATUS_PATTERNS:
        if pat.search(t):
            return status
    return None


def find_players(text: str, ros: dict[str, tuple[str, str]], team_hint: str | None) -> list[tuple[str, str, str]]:
    """[(display name, team, segment)] for each roster player named in the text (no status logic)."""
    return [(n, t, seg) for n, t, seg, _ in extract_mentions(text, ros, team_hint, require_status=False)]


_CONNECTORS = {"and", "or", "plus", "also", "both", "nor"}


def _segments(text: str) -> list[str]:
    return [s for s in re.split(r"\n+|(?<=[.!?])\s+", text) if s.strip()]


def extract_mentions(text: str, ros: dict[str, tuple[str, str]], team_hint: str | None,
                     require_status: bool = True) -> list[tuple[str, str, str, str | None]]:
    """[(display name, team, segment, status)] with each status scoped to its own player:
      1. a status inside the parenthesis right after the name ("Josh Giddey (OUT tonight - ankle)")
      2. otherwise the text after the player's group, up to the next player ("Huerter and Reed are out",
         "Nesmith - Probable"); a group = names separated only by commas/and/or/hyphens
      3. otherwise the text before the group since the previous player ("QUESTIONABLE: Murray ...", "No X or Y")
      4. otherwise a status header earlier in the same segment carries over (list-style injury posts)
    No whole-post fallback: a name without a scoped status is dropped (require_status) or returned with None."""
    found: dict[str, tuple[str, str, str, str | None]] = {}
    for seg in _segments(text):
        parens: list[str] = []

        def _mark(m: re.Match, parens: list[str] = parens) -> str:
            parens.append(m.group(1))
            return f" zzparen{len(parens) - 1}zz "

        segn = norm_player(re.sub(r"\(([^)]*)\)", _mark, seg)) or ""
        padded = f" {segn} "
        spans: list[tuple[int, int, str]] = []
        for k in ros:
            i = padded.find(f" {k} ")
            while i >= 0:
                spans.append((i + 1, i + 1 + len(k), k))
                i = padded.find(f" {k} ", i + 1)
        if team_hint:
            last: dict[str, list[str]] = {}
            for k, (_, team) in ros.items():
                if team == team_hint:
                    last.setdefault(k.split()[-1], []).append(k)
            for ln, keys in last.items():
                if len(keys) == 1 and len(ln) > 3:
                    i = padded.find(f" {ln} ")
                    while i >= 0:
                        spans.append((i + 1, i + 1 + len(ln), keys[0]))
                        i = padded.find(f" {ln} ", i + 1)
        spans.sort(key=lambda x: (x[0], -(x[1] - x[0])))
        clean: list[tuple[int, int, str]] = []
        for sp in spans:
            if clean and sp[0] < clean[-1][1]:
                continue
            clean.append(sp)
        if not clean:
            continue
        groups: list[list[tuple[int, int, str]]] = [[clean[0]]]
        for prev, cur in itertools.pairwise(clean):
            gap = [w for w in padded[prev[1]:cur[0]].split() if not re.fullmatch(r"zzparen\d+zz", w)]
            if all(w in _CONNECTORS for w in gap):
                groups[-1].append(cur)
            else:
                groups.append([cur])
        header: str | None = None
        for gi, grp in enumerate(groups):
            start, end = grp[0][0], grp[-1][1]
            nxt = groups[gi + 1][0][0] if gi + 1 < len(groups) else len(padded)
            prv = groups[gi - 1][-1][1] if gi > 0 else 0
            after = re.sub(r"zzparen\d+zz", " ", padded[end:nxt])
            before = re.sub(r"zzparen\d+zz", " ", padded[prv:start]).strip()
            st_after = classify(after)
            st_before = "out" if re.fullmatch(r"(.* )?no", before) else classify(before)
            if st_before and not st_after:
                header = st_before
            group_status = st_after or st_before or header
            for _sp_start, sp_end, k in grp:
                own = None
                m = re.match(r"\s*zzparen(\d+)zz", padded[sp_end:])
                if m:
                    own = classify(parens[int(m.group(1))])
                status = own or group_status
                if status is None and require_status:
                    continue
                if k not in found or (found[k][3] is None and status):
                    name, team = ros[k]
                    found[k] = (name, team, seg, status)
    return list(found.values())


def parse_posts(con, since: dt.datetime | None = None) -> int:
    """(Re)build mentions for credible posts since `since`; link each to the official injury report."""
    con.execute(DDL)
    _ensure_source_tables(con)
    posts = con.execute("""SELECT id, posted_at, text, team_code FROM x_posts WHERE credible
                           AND (? IS NULL OR posted_at >= ?)""", [since, since]).fetchall()
    n = 0
    for pid, posted, text, team_hint in posts:
        ros = roster(con, posted.astimezone(ET).date())
        for name, team, sent, status in extract_mentions(text, ros, team_hint):
            mid = "xm_" + hashlib.sha1(f"{pid}|{norm_player(name)}".encode()).hexdigest()[:16]
            off = _official_link(con, name, team, posted, status)
            con.execute("""INSERT INTO x_mentions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                           ON CONFLICT (mention_id) DO UPDATE SET official_change_id=excluded.official_change_id,
                             official_ts=excluded.official_ts, official_status=excluded.official_status,
                             lead_vs_official_min=excluded.lead_vs_official_min,
                             already_known=excluded.already_known, prior_report_status=excluded.prior_report_status""",
                        [mid, pid, name, team, status, sent[:500], *off])
            n += 1
    return n


def _official_link(con, player: str, team: str, posted: dt.datetime, status: str) -> list:
    """[change_id, official_ts, official_status, lead_min, already_known, prior_report_status]."""
    key = norm_player(player)
    changes = [r for r in con.execute(
        """SELECT change_id, detected_at, new_status, player FROM injury_changes
           WHERE team_code = ? AND detected_at BETWEEN ? AND ?""",
        [team, posted - dt.timedelta(hours=12), posted + dt.timedelta(hours=24)]).fetchall()
        if norm_player(r[3]) == key]
    consistent = [c for c in changes if OFFICIAL_MAP.get(c[2]) == status or
                  (status in OUT_LIKE and OFFICIAL_MAP.get(c[2]) in OUT_LIKE)]
    pool = consistent or changes
    best = min(pool, key=lambda c: abs((c[1] - posted).total_seconds()), default=None)
    prior = con.execute(
        """SELECT status, player FROM injury_reports WHERE team_code = ? AND report_ts = (
             SELECT max(report_ts) FROM injury_reports WHERE report_ts <= ?)""", [team, posted]).fetchall()
    prior_status = next((s for s, p in prior if norm_player(p) == key), None)
    already = prior_status is not None and (OFFICIAL_MAP.get(prior_status) == status or
                                            (status in OUT_LIKE and OFFICIAL_MAP.get(prior_status) in OUT_LIKE))
    if best is None:
        return [None, None, None, None, already, prior_status]
    return [best[0], best[1], best[2], (best[1] - posted).total_seconds() / 60, already, prior_status]


# ---------------------------------------------------------------- price moves

BOOKS = ("retail", "pinnacle", "kalshi", "polymarket")


def _event_for(con, team: str, posted: dt.datetime) -> str | None:
    rows = con.execute(
        """SELECT event_key, min(start_time) st FROM odds_snapshots WHERE league='nba' AND start_time > ?
           AND start_time < ? GROUP BY 1 ORDER BY st""",
        [posted - dt.timedelta(hours=3), posted + dt.timedelta(hours=48)]).fetchall()
    for k, _ in rows:
        if team in k.split(":", 2)[2].split("~"):
            return k
    return None


def _series(con, key: str, book: str, market: str, selection: str, participant: str | None,
            lo: dt.datetime, hi: dt.datetime) -> list[tuple]:
    rows = con.execute(
        """SELECT ts, line, price_decimal, prob_mid, participant FROM odds_snapshots
           WHERE event_key IN (SELECT ? UNION SELECT source_key FROM event_map WHERE canonical_key = ?)
             AND book = ? AND market = ? AND period = 'game' AND selection = ? AND ts BETWEEN ? AND ?
             AND price_kind IN ('live', 'current') AND NOT is_alternate ORDER BY ts""",
        [key, key, book, market, selection, lo, hi]).fetchall()
    if participant:
        rows = [r for r in rows if norm_player(r[4]) == norm_player(participant)]
    out = []
    for ts, line, dec, mid, _ in rows:
        price = dec if dec and dec > 1 else (1 / mid if mid and 0 < mid < 1 else None)
        if price:
            out.append((ts, line, price))
    return out


def _move(series: list[tuple], posted: dt.datetime, min_cents: float = 2.0):
    before = [x for x in series if x[0] <= posted]
    after = [x for x in series if x[0] > posted]
    if not before:
        return None
    b = before[-1]
    ab = odds.decimal_to_american(b[2])
    last_unchanged = None
    for x in after:
        line_moved = x[1] != b[1]
        cents = american_cents(ab, odds.decimal_to_american(x[2]))
        if line_moved or cents >= min_cents:
            return b, last_unchanged, x, round(cents, 1)
        last_unchanged = x
    return b, last_unchanged, None, None


def measure_moves(con, since: dt.datetime | None = None, horizon_h: float = 6.0, teammates: int = 4) -> int:
    """Fill x_signal_events for mentions (credible, not already known) posted since `since`."""
    from bk_lab.models.redistribution import redistribute

    con.execute(DDL)
    rows = con.execute(
        """SELECT m.mention_id, m.post_id, p.posted_at, p.author, p.tier, m.player, m.team_code, m.status
           FROM x_mentions m JOIN x_posts p ON p.id = m.post_id
           WHERE NOT coalesce(m.already_known, FALSE) AND (? IS NULL OR p.posted_at >= ?)""", [since, since]).fetchall()
    n = 0
    for mid, pid, posted, author, tier, player, team, status in rows:
        key = _event_for(con, team, posted)
        if key is None:
            continue
        targets: list[tuple[str, str, str | None, str]] = []  # (market, selection, participant, role)
        for mkt in ("player_points", "player_rebounds", "player_assists", "player_threes", "player_pra"):
            targets.append((mkt, "over", player, "player"))
        if status in OUT_LIKE or status == "available":
            direction = "out" if status in OUT_LIKE else "return"
            try:
                mates = redistribute(con, team, player, posted.astimezone(ET).date(), direction)[:teammates]
            except Exception:  # noqa: BLE001 - no box scores yet
                mates = []
            for p in mates:
                for mkt in ("player_points", "player_rebounds", "player_assists"):
                    targets.append((mkt, "over", p.player, "teammate"))
        targets += [("moneyline", team, None, "game"), ("spread", team, None, "game"), ("total", "over", None, "game")]
        for book in BOOKS:
            for market, sel, part, role in targets:
                s = _series(con, key, book, market, sel, part, posted - dt.timedelta(hours=6),
                            posted + dt.timedelta(hours=horizon_h))
                mv = _move(s, posted)
                if mv is None:
                    continue
                b, lu, x, cents = mv
                gaps = [(s[i + 1][0] - s[i][0]).total_seconds() / 60 for i in range(len(s) - 1)]
                res = statistics.median(gaps) if gaps else None
                lo = ((lu[0] if lu else posted) - posted).total_seconds() / 60 if x else None
                hi = (x[0] - posted).total_seconds() / 60 if x else None
                con.execute(
                    """INSERT INTO x_signal_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT (mention_id, book, market, participant, selection) DO UPDATE SET
                         last_unchanged_ts=excluded.last_unchanged_ts, move_ts=excluded.move_ts,
                         line_after=excluded.line_after, price_after=excluded.price_after,
                         lead_min_lo=excluded.lead_min_lo, lead_min_hi=excluded.lead_min_hi, cents=excluded.cents,
                         line_delta=excluded.line_delta, resolution_min=excluded.resolution_min,
                         observed_until=excluded.observed_until""",
                    [mid, pid, posted, author, tier, player, status, role, book, key, market, part or "", sel,
                     b[1], b[2], b[0], lu[0] if lu else None, x[0] if x else None, x[1] if x else None,
                     x[2] if x else None, lo, hi, cents,
                     (x[1] - b[1]) if x and x[1] is not None and b[1] is not None else None, res,
                     s[-1][0] if s else None])
                n += 1
    return n


# ---------------------------------------------------------------- summary

def summarize(con) -> dict:
    """Headline numbers for the research doc / nightly report. Medians; n reported with everything."""
    con.execute(DDL)
    out: dict = {}
    off = con.execute("""SELECT lead_vs_official_min FROM x_mentions m JOIN x_posts p ON p.id = m.post_id
                         WHERE p.credible AND NOT coalesce(already_known, FALSE) AND lead_vs_official_min IS NOT NULL
                      """).fetchall()
    v = [r[0] for r in off]
    out["vs_official"] = {"n": len(v), "median_lead_min": statistics.median(v) if v else None,
                          "share_x_first": sum(x > 0 for x in v) / len(v) if v else None}
    lag = [r[0] for r in con.execute("""SELECT epoch(seen_at - posted_at) / 60 FROM x_posts
                                        WHERE credible AND seen_at IS NOT NULL""").fetchall()]
    out["pm_read_lag"] = {"n": len(lag), "median_min": statistics.median(lag) if lag else None}
    for book in BOOKS:
        rows = con.execute("""SELECT lead_min_lo, lead_min_hi, cents, resolution_min FROM x_signal_events
                              WHERE book = ? AND role IN ('player', 'teammate')""", [book]).fetchall()
        moved = [r for r in rows if r[1] is not None]
        out[book] = {
            "markets_tracked": len(rows), "moved": len(moved),
            "median_lead_lo_min": statistics.median(r[0] for r in moved) if moved else None,
            "median_lead_hi_min": statistics.median(r[1] for r in moved) if moved else None,
            "median_cents": statistics.median(r[2] for r in moved) if moved else None,
            "share_unmoved_at_5min": (sum(1 for r in moved if r[0] >= 5) / len(moved)) if moved else None,
            "median_resolution_min": statistics.median(r[3] for r in rows if r[3]) if any(r[3] for r in rows) else None,
        }
    return out
