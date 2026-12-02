"""Pinnacle guest (public, unauthenticated) API adapter.

Endpoints (no key needed as of 2026-12):
  GET https://guest.api.arcadia.pinnacle.com/0.1/leagues/{league_id}/matchups
  GET https://guest.api.arcadia.pinnacle.com/0.1/leagues/{league_id}/markets/straight
Prices are American odds. We only keep pre-game prices (start_time > fetch time); the last pre-game
snapshot is our Pinnacle close.
"""

from __future__ import annotations

import datetime as dt

from bk_lab import odds, teams
from bk_lab.ingest.base import PriceRow, event_key, parse_ts, register, utcnow
from bk_lab.ingest.http import PoliteClient

BASE = "https://guest.api.arcadia.pinnacle.com/0.1"

# league code -> (sport, pinnacle league id). IDs discovered via /sports/{id}/leagues (2026-12-02).
LEAGUES: dict[str, tuple[str, int]] = {
    "nba": ("basketball", 487),
    "ncaab": ("basketball", 493),
    "nbb": ("basketball", 293),  # Brazil - Novo Basquete Brasil
    "korisliiga": ("basketball", 408),
    "nhl": ("hockey", 1456),
    "liiga": ("hockey", 1401),  # Finland - SM Liiga
    "epl": ("soccer", 1980),
    "ucl": ("soccer", 2627),
    "laliga": ("soccer", 2196),
    "bundesliga": ("soccer", 1842),
    "seriea": ("soccer", 2436),
    "ligue1": ("soccer", 2036),
    "mls": ("soccer", 2663),
    "brasileirao": ("soccer", 1834),
}

PERIODS = {
    "basketball": {0: "game", 1: "1h", 2: "2h", 3: "q1", 4: "q2", 5: "q3", 6: "q4"},
    "hockey": {0: "game", 1: "p1", 2: "p2", 3: "p3"},
    "soccer": {0: "game", 1: "1h", 2: "2h"},
}

PROP_UNITS = {
    "Points": "points",
    "Rebounds": "rebounds",
    "Assists": "assists",
    "Threes Made": "threes",
    "Pts & Rebs & Asts": "pra",
    "Goals": "goals",
    "Shots On Goal": "shots_on_goal",
    "Saves": "saves",
}


def _period(sport: str, n: int) -> str:
    return PERIODS.get(sport, {}).get(n, f"per{n}")


def _teams(participants: list[dict]) -> tuple[str | None, str | None]:
    home = next((p["name"] for p in participants if p.get("alignment") == "home"), None)
    away = next((p["name"] for p in participants if p.get("alignment") == "away"), None)
    return home, away


def parse(league: str, matchups: list[dict], markets: list[dict], ts: dt.datetime) -> list[PriceRow]:
    sport, _ = LEAGUES[league]
    by_id = {m["id"]: m for m in matchups}
    rows: list[PriceRow] = []
    for mk in markets:
        mu = by_id.get(mk.get("matchupId"))
        if mu is None or mk.get("status", "open") != "open":
            continue
        is_prop = bool(mu.get("special")) and mu["special"].get("category") == "Player Props"
        if mu.get("type") == "matchup":
            if mu.get("units") != "Regular" or mu.get("parentId"):
                continue  # corners/bookings/etc. sub-matchups: skip for now
            home, away = _teams(mu.get("participants", []))
            start = parse_ts(mu.get("startTime"))
        elif is_prop and mu.get("parent"):
            home, away = _teams(mu["parent"].get("participants", []))
            start = parse_ts(mu["parent"].get("startTime") or mu.get("startTime"))
        else:
            continue  # futures and other specials
        if mu.get("isLive") or (start and start <= ts):
            continue
        key = event_key(league, start, home, away)
        h, a = teams.canon(league, home), teams.canon(league, away)
        max_stake = next((lim["amount"] for lim in mk.get("limits", []) if lim.get("type") == "maxRiskStake"), None)
        common = dict(
            ts=ts, source="pinnacle", book="pinnacle", sport=sport, league=league, event_key=key,
            source_event_id=str(mu.get("parentId") or mu["id"]), start_time=start, home=home, away=away,
            period=_period(sport, mk.get("period", 0)), max_stake=max_stake,
            is_alternate=bool(mk.get("isAlternate")), source_market_id=mk.get("key"),
        )
        mtype = mk.get("type")
        for pr in mk.get("prices", []):
            price = pr.get("price")
            if price is None:
                continue
            try:
                dec = odds.american_to_decimal(price)
            except ValueError:
                continue
            desig = pr.get("designation")
            if is_prop:
                names = {p["id"]: p["name"] for p in mu.get("participants", [])}
                side = names.get(pr.get("participantId"), "").lower()
                if side not in ("over", "under"):
                    continue
                units = mu.get("units", "")
                desc = mu["special"].get("description", "")
                player = desc.split(" Total ")[0] if " Total " in desc else desc
                rows.append(PriceRow(**common, market=f"player_{PROP_UNITS.get(units, units.lower().replace(' ', '_'))}",
                                     selection=side, participant=player, line=pr.get("points"), price_decimal=dec))
            elif mtype == "moneyline":
                sel = {"home": h, "away": a, "draw": "draw"}.get(desig)
                if sel:
                    rows.append(PriceRow(**common, market="moneyline", selection=sel, price_decimal=dec))
            elif mtype == "spread":
                sel = {"home": h, "away": a}.get(desig)
                if sel:
                    rows.append(PriceRow(**common, market="spread", selection=sel, line=pr.get("points"),
                                         price_decimal=dec))
            elif mtype == "total":
                if desig in ("over", "under"):
                    rows.append(PriceRow(**common, market="total", selection=desig, line=pr.get("points"),
                                         price_decimal=dec))
            elif mtype == "team_total":
                team = {"home": h, "away": a}.get(mk.get("side"))
                if desig in ("over", "under") and team:
                    rows.append(PriceRow(**common, market="team_total", selection=desig, participant=team,
                                         line=pr.get("points"), price_decimal=dec))
    return rows


@register
class PinnacleAdapter:
    name = "pinnacle"
    leagues = LEAGUES

    def __init__(self, client: PoliteClient | None = None):
        self.client = client or PoliteClient(min_interval=1.0)

    def fetch(self, league: str, **kwargs) -> list[PriceRow]:
        _, lid = LEAGUES[league]
        ts = utcnow()
        matchups = self.client.get_json(f"{BASE}/leagues/{lid}/matchups")
        markets = self.client.get_json(f"{BASE}/leagues/{lid}/markets/straight")
        return parse(league, matchups, markets, ts)
