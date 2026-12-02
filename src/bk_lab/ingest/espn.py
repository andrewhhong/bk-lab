"""ESPN public scoreboard adapter: schedule/results (EventRow) plus optional display odds.

  GET https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/scoreboard?dates=YYYYMMDD
ESPN's odds block is labelled with a provider display name. We only ingest providers listed in
`retail.espn_provider_map` (default: the bundled test fixture "ExampleBook" -> book "retail").
Before tip-off ESPN's "close" is the *current* displayed line; we label it price_kind="current"
until the game starts, then "close". This is public display data read from ESPN, not from a sportsbook.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from bk_lab import odds, teams
from bk_lab.ingest.base import PriceRow, event_key, parse_ts, register, utcnow
from bk_lab.ingest.http import PoliteClient

BASE = "https://site.api.espn.com/apis/site/v2/sports"

# league -> (sport, espn path, extra params)
LEAGUES: dict[str, tuple[str, str, dict]] = {
    "nba": ("basketball", "basketball/nba", {}),
    "ncaab": ("basketball", "basketball/mens-college-basketball", {"groups": "50", "limit": "400"}),
    "nhl": ("hockey", "hockey/nhl", {}),
    "epl": ("soccer", "soccer/eng.1", {}),
    "ucl": ("soccer", "soccer/uefa.champions", {}),
    "laliga": ("soccer", "soccer/esp.1", {}),
    "bundesliga": ("soccer", "soccer/ger.1", {}),
    "seriea": ("soccer", "soccer/ita.1", {}),
    "ligue1": ("soccer", "soccer/fra.1", {}),
    "mls": ("soccer", "soccer/usa.1", {}),
    "brasileirao": ("soccer", "soccer/bra.1", {}),
}


@dataclass(slots=True)
class EventRow:
    event_key: str
    source: str
    source_event_id: str
    sport: str
    league: str
    start_time: dt.datetime | None
    home: str | None
    away: str | None
    home_code: str | None
    away_code: str | None
    state: str  # pre | in | post
    status_detail: str
    home_score: float | None
    away_score: float | None
    updated_at: dt.datetime


def _num(x) -> float | None:
    try:
        return float(str(x).lstrip("ou+").replace("+", ""))
    except (TypeError, ValueError):
        return None


def _am(x) -> float | None:
    if x in (None, "", "EVEN", "even"):
        return 2.0 if x in ("EVEN", "even") else None
    try:
        return odds.american_to_decimal(float(str(x).replace("+", "")))
    except ValueError:
        return None


def _competitors(comp: dict) -> tuple[dict, dict]:
    cs = comp.get("competitors", [])
    home = next((c for c in cs if c.get("homeAway") == "home"), cs[0] if cs else {})
    away = next((c for c in cs if c.get("homeAway") == "away"), cs[1] if len(cs) > 1 else {})
    return home, away


def _team_name(c: dict) -> str | None:
    t = c.get("team") or {}
    return t.get("displayName") or t.get("name")


def parse_events(league: str, data: dict, ts: dt.datetime) -> list[EventRow]:
    sport = LEAGUES[league][0]
    out = []
    for ev in data.get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        h, a = _competitors(comp)
        start = parse_ts(comp.get("date") or ev.get("date"))
        st = (ev.get("status") or comp.get("status") or {}).get("type", {})
        hn, an = _team_name(h), _team_name(a)
        out.append(EventRow(
            event_key=event_key(league, start, hn, an), source="espn", source_event_id=str(ev.get("id")),
            sport=sport, league=league, start_time=start, home=hn, away=an,
            home_code=teams.canon(league, hn), away_code=teams.canon(league, an),
            state=st.get("state", ""), status_detail=st.get("detail", ""),
            home_score=_num(h.get("score")) if st.get("state") != "pre" else None,
            away_score=_num(a.get("score")) if st.get("state") != "pre" else None,
            updated_at=ts,
        ))
    return out


def _provider_map(provider_map: dict[str, str] | None) -> dict[str, str]:
    if provider_map is not None:
        return {str(k).lower().replace(" ", ""): str(v) for k, v in provider_map.items()}
    from bk_lab import config
    return dict(config.load().retail.espn_provider_map)


def parse_odds(league: str, data: dict, ts: dt.datetime,
               provider_map: dict[str, str] | None = None) -> list[PriceRow]:
    """Parse ESPN odds blocks. Only providers in provider_map are kept; values become odds_snapshots.book."""
    pmap = _provider_map(provider_map)
    sport = LEAGUES[league][0]
    rows: list[PriceRow] = []
    for ev in data.get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        h, a = _competitors(comp)
        hn, an = _team_name(h), _team_name(a)
        hc, ac = teams.canon(league, hn), teams.canon(league, an)
        start = parse_ts(comp.get("date") or ev.get("date"))
        state = (ev.get("status") or {}).get("type", {}).get("state", "pre")
        for o in comp.get("odds") or []:
            raw = (o.get("provider") or {}).get("name", "").lower().replace(" ", "")
            if raw not in pmap:
                continue
            book = pmap[raw]
            common = dict(ts=ts, source="espn", book=book, sport=sport, league=league,
                          event_key=event_key(league, start, hn, an), source_event_id=str(ev.get("id")),
                          start_time=start, home=hn, away=an, period="game")
            for kind in ("open", "close"):
                pk = "open" if kind == "open" else ("current" if state == "pre" else "close")

                def add(market, sel, block, line=None, common=common, pk=pk):
                    dec = _am((block or {}).get("odds"))
                    if dec:
                        rows.append(PriceRow(**common, market=market, selection=sel, line=line, price_decimal=dec,
                                             price_kind=pk))

                ml = o.get("moneyline") or {}
                add("moneyline", hc, (ml.get("home") or {}).get(kind))
                add("moneyline", ac, (ml.get("away") or {}).get(kind))
                if kind == "close" and (o.get("drawOdds") or {}).get("moneyLine") is not None:
                    add("moneyline", "draw", {"odds": o["drawOdds"]["moneyLine"]})
                sp = o.get("pointSpread") or {}
                for side, code in (("home", hc), ("away", ac)):
                    blk = (sp.get(side) or {}).get(kind)
                    if blk:
                        add("spread", code, blk, _num(blk.get("line")))
                tot = o.get("total") or {}
                for side in ("over", "under"):
                    blk = (tot.get(side) or {}).get(kind)
                    if blk:
                        add("total", side, blk, _num(blk.get("line")))
    return rows


@register
class EspnAdapter:
    name = "espn"
    leagues = LEAGUES

    def __init__(self, client: PoliteClient | None = None):
        self.client = client or PoliteClient(min_interval=0.5)

    def _get(self, league: str, date: dt.date | None) -> dict:
        _, path, extra = LEAGUES[league]
        params = dict(extra)
        if date:
            params["dates"] = date.strftime("%Y%m%d")
        return self.client.get_json(f"{BASE}/{path}/scoreboard", params=params)

    def fetch(self, league: str, date: dt.date | None = None, **kwargs) -> list[PriceRow]:
        return parse_odds(league, self._get(league, date), utcnow())

    def fetch_events(self, league: str, date: dt.date | None = None) -> list[EventRow]:
        return parse_events(league, self._get(league, date), utcnow())

    def fetch_both(self, league: str, date: dt.date | None = None) -> tuple[list[EventRow], list[PriceRow]]:
        data, ts = self._get(league, date), utcnow()
        return parse_events(league, data, ts), parse_odds(league, data, ts)
