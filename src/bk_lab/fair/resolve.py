"""Cross-source event resolution for leagues without a full alias table (NCAAB, soccer, Liiga, NBB).

Exact event keys already match for NBA/NHL. For other leagues, team spellings differ by source
("Jackson St" vs "Jackson State", "Memphis Tigers" vs "Memphis", "Arsenal FC" vs "Arsenal").
We map every source's event_key onto an *anchor* key (Pinnacle's by default, since Pinnacle is the
sharp reference) on the same ET date:

  team score  = containment |A∩B| / min(|A|,|B|) over normalised name tokens (ties broken by Jaccard)
  event score = both team assignments (either order), take the better one
  accept      = each team's containment >= MIN_TEAM and the best anchor is unique (no tie on score)

Results go to the `event_map` table (source_key -> canonical_key, score). Exact matches score 2.0.
"""

from __future__ import annotations

from dataclasses import dataclass

STOP = {"fc", "afc", "cf", "sc", "ac", "cd", "club", "the", "of", "university", "univ", "de", "and", "hc"}
NORMAL = {"state": "st", "saint": "st", "mount": "mt", "fort": "ft", "intl": "international"}
MIN_TEAM = 0.5

DDL = """CREATE TABLE IF NOT EXISTS event_map (
    league VARCHAR, source_key VARCHAR, canonical_key VARCHAR, score DOUBLE, method VARCHAR,
    PRIMARY KEY (league, source_key))"""


def tokens(team_slug: str) -> frozenset[str]:
    out = []
    for t in team_slug.lower().replace("_", "-").split("-"):
        if not t or t in STOP:
            continue
        out.append(NORMAL.get(t, t))
    return frozenset(out)


def team_score(a: str, b: str) -> tuple[float, float]:
    """(containment, jaccard) between two team slugs/codes."""
    if a == b:
        return 1.0, 1.0
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0, 0.0
    inter = len(ta & tb)
    return inter / min(len(ta), len(tb)), inter / len(ta | tb)


def split_key(key: str) -> tuple[str, str, str, str]:
    league, day, pair = key.split(":", 2)
    a, b = pair.split("~", 1)
    return league, day, a, b


@dataclass
class Match:
    source_key: str
    canonical_key: str | None
    score: float
    method: str  # exact | fuzzy | ambiguous | none


def _pair_score(a: str, b: str, x: str, y: str) -> tuple[float, float, float]:
    """Best assignment of (a,b) onto (x,y): returns (min containment, sum containment, sum jaccard)."""
    best = (0.0, 0.0, 0.0)
    for p, q in ((x, y), (y, x)):
        (ca, ja), (cb, jb) = team_score(a, p), team_score(b, q)
        cand = (min(ca, cb), ca + cb, ja + jb)
        best = max(best, cand)
    return best


def match_key(key: str, anchors: list[str]) -> Match:
    if key in anchors:
        return Match(key, key, 2.0, "exact")
    league, day, a, b = split_key(key)
    scored = []
    for anc in anchors:
        al, ad, x, y = split_key(anc)
        if al != league or ad != day:
            continue
        mn, sm, jac = _pair_score(a, b, x, y)
        if mn >= MIN_TEAM:
            scored.append(((sm, jac), anc))
    if not scored:
        return Match(key, None, 0.0, "none")
    scored.sort(reverse=True)
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return Match(key, None, scored[0][0][0], "ambiguous")
    return Match(key, scored[0][1], scored[0][0][0], "fuzzy")


def resolve(con, league: str, anchor_source: str = "pinnacle") -> list[Match]:
    """Map all event keys of `league` onto anchor-source keys; persist in event_map. Returns all matches."""
    con.execute(DDL)
    anchors = [r[0] for r in con.execute(
        "SELECT DISTINCT event_key FROM odds_snapshots WHERE league=? AND source=?", [league, anchor_source]
    ).fetchall()]
    others = [r[0] for r in con.execute(
        """SELECT DISTINCT event_key FROM odds_snapshots WHERE league=? AND source<>?
           UNION SELECT DISTINCT event_key FROM events WHERE league=?""", [league, anchor_source, league]
    ).fetchall()]
    matches = [Match(k, k, 2.0, "exact") for k in anchors]
    matches += [match_key(k, anchors) for k in others if k not in anchors]
    for m in matches:
        con.execute(
            """INSERT INTO event_map VALUES (?,?,?,?,?) ON CONFLICT (league, source_key) DO UPDATE SET
               canonical_key=excluded.canonical_key, score=excluded.score, method=excluded.method""",
            [league, m.source_key, m.canonical_key, m.score, m.method])
    return matches
