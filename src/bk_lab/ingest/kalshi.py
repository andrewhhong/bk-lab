"""Kalshi public market-data adapter (no auth needed for reads).

  GET https://api.elections.kalshi.com/trade-api/v2/events?series_ticker=...&status=open&with_nested_markets=true
Each market is a binary contract. We emit both sides: YES (yes_bid/yes_ask) and NO (no_bid/no_ask):
  game:   YES = team wins                      NO = other team wins
  spread: YES = team wins by over X            NO = other team +X
  total:  YES = over X                         NO = under X
  props:  YES = player X+ (floor_strike X-0.5) NO = under
Prices are in probability units (dollars per $1 contract). price_decimal = 1/ask, before Kalshi fees.
Kalshi doesn't publish game start time in these objects; the ET date comes from the event ticker.
"""

from __future__ import annotations

import datetime as dt
import re

from bk_lab import teams
from bk_lab.ingest.base import PriceRow, event_key, register, utcnow
from bk_lab.ingest.http import PoliteClient

BASE = "https://api.elections.kalshi.com/trade-api/v2"

# league -> (sport, {series_ticker: market})
LEAGUES: dict[str, tuple[str, dict[str, str]]] = {
    "nba": ("basketball", {
        "KXNBAGAME": "moneyline", "KXNBASPREAD": "spread", "KXNBATOTAL": "total",
        "KXNBAPTS": "player_points", "KXNBAREB": "player_rebounds", "KXNBAAST": "player_assists",
        "KXNBA3PT": "player_threes", "KXNBAPRA": "player_pra",
    }),
    "ncaab": ("basketball", {"KXNCAAMBGAME": "moneyline", "KXNCAAMBSPREAD": "spread", "KXNCAAMBTOTAL": "total"}),
    "nhl": ("hockey", {"KXNHLGAME": "moneyline", "KXNHLSPREAD": "spread", "KXNHLTOTAL": "total"}),
}

_MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}
_DATE_RE = re.compile(r"-(\d{2})([A-Z]{3})(\d{2})")


def ticker_date(event_ticker: str) -> dt.date | None:
    m = _DATE_RE.search(event_ticker)
    if not m or m.group(2) not in _MONTHS:
        return None
    return dt.date(2000 + int(m.group(1)), _MONTHS[m.group(2)], int(m.group(3)))


def _f(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v


def _quote(bid, ask) -> dict:
    bid, ask = _f(bid), _f(ask)
    bid = bid if bid and bid > 0 else None
    ask = ask if ask and 0 < ask < 1 else None
    mid = (bid + ask) / 2 if bid is not None and ask is not None else None
    return dict(prob_bid=bid, prob_ask=ask, prob_mid=mid, price_decimal=(1 / ask) if ask else None)


def _event_teams(title: str) -> tuple[str, str] | None:
    # "Denver vs Philadelphia" or "Denver vs Philadelphia: Spread"
    base = title.split(":")[0]
    parts = re.split(r"\s+(?:vs\.?|at|@)\s+", base)
    return (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else None


def parse(league: str, series: str, events: list[dict], ts: dt.datetime) -> list[PriceRow]:
    sport, series_map = LEAGUES[league]
    market = series_map[series]
    rows: list[PriceRow] = []
    for ev in events:
        pair = _event_teams(ev.get("title", ""))
        if not pair:
            continue
        ta, tb = (teams.canon(league, t) for t in pair)
        day = ticker_date(ev["event_ticker"])
        key = event_key(league, day, pair[0], pair[1])
        common = dict(ts=ts, source="kalshi", book="kalshi", sport=sport, league=league, event_key=key,
                      source_event_id=ev["event_ticker"], start_time=None, home=None, away=None,
                      market=market, period="game")
        for m in ev.get("markets", []):
            if m.get("status") not in ("active", "open", None):
                continue
            yes = _quote(m.get("yes_bid_dollars"), m.get("yes_ask_dollars"))
            no = _quote(m.get("no_bid_dollars"), m.get("no_ask_dollars"))
            vol = _f(m.get("volume_fp")) or _f(m.get("open_interest_fp"))
            extra = dict(source_market_id=m["ticker"], volume=vol)
            strike = _f(m.get("floor_strike"))
            if market == "moneyline":
                code = m["ticker"].rsplit("-", 1)[-1]
                sel = teams.canon(league, code) if teams.is_known(league, code) else teams.canon(
                    league, m.get("yes_sub_title") or code)
                other = tb if sel == ta else ta if sel == tb else None
                rows.append(PriceRow(**common, selection=sel, **yes, **extra))
                if other:
                    rows.append(PriceRow(**common, selection=other, **no, **extra))
            elif market == "spread" and strike is not None:
                name = re.split(r"\s+wins by", m.get("yes_sub_title") or m.get("title", ""))[0]
                sel = teams.canon(league, name)
                other = tb if sel == ta else ta if sel == tb else None
                rows.append(PriceRow(**common, selection=sel, line=-strike, **yes, **extra))
                if other:
                    rows.append(PriceRow(**common, selection=other, line=strike, **no, **extra))
            elif market == "total" and strike is not None:
                rows.append(PriceRow(**common, selection="over", line=strike, **yes, **extra))
                rows.append(PriceRow(**common, selection="under", line=strike, **no, **extra))
            elif market.startswith("player_") and strike is not None:
                player = (m.get("title") or "").split(":")[0].strip()
                rows.append(PriceRow(**common, selection="over", participant=player, line=strike, **yes, **extra))
                rows.append(PriceRow(**common, selection="under", participant=player, line=strike, **no, **extra))
    return rows


@register
class KalshiAdapter:
    name = "kalshi"
    leagues = LEAGUES

    def __init__(self, client: PoliteClient | None = None):
        # Kalshi publishes no unauthenticated limit; we self-cap at ~2 req/s (docs/research/free-data-sources.md).
        self.client = client or PoliteClient(min_interval=0.5)

    def fetch(self, league: str, series: list[str] | None = None, **kwargs) -> list[PriceRow]:
        _, series_map = LEAGUES[league]
        rows: list[PriceRow] = []
        for s in series or list(series_map):
            ts = utcnow()
            events, cursor = [], None
            for _ in range(10):  # page cap
                params = {"series_ticker": s, "status": "open", "with_nested_markets": "true", "limit": 200}
                if cursor:
                    params["cursor"] = cursor
                data = self.client.get_json(f"{BASE}/events", params=params)
                events += data.get("events", [])
                cursor = data.get("cursor")
                if not cursor:
                    break
            rows += parse(league, s, events, ts)
        return rows
