"""Polymarket public Gamma API adapter (no auth).

  GET https://gamma-api.polymarket.com/events?series_id=<id>&closed=false&end_date_min=<now>
Game events (slug like nba-den-phi-2026-12-02) carry many binary markets tagged with sportsMarketType.
bestBid/bestAsk quote the first outcome; the second outcome's quote is the complement.
price_decimal = 1/ask (before any fees).
"""

from __future__ import annotations

import datetime as dt
import json
import re

from bk_lab import teams
from bk_lab.ingest.base import PriceRow, event_key, parse_ts, register, utcnow
from bk_lab.ingest.http import PoliteClient

BASE = "https://gamma-api.polymarket.com"

# league -> (sport, series_id) from GET /sports (2026-12-02)
LEAGUES: dict[str, tuple[str, str]] = {
    "nba": ("basketball", "10345"),
    "ncaab": ("basketball", "10470"),
    "nhl": ("hockey", "10346"),
    "epl": ("soccer", "10188"),
    "brasileirao": ("soccer", "10359"),
}

# sportsMarketType -> (market, period)
TYPES: dict[str, tuple[str, str]] = {
    "moneyline": ("moneyline", "game"),
    "first_half_moneyline": ("moneyline", "1h"),
    "spreads": ("spread", "game"),
    "first_half_spreads": ("spread", "1h"),
    "q1_spreads": ("spread", "q1"),
    "totals": ("total", "game"),
    "first_half_totals": ("total", "1h"),
    "q1_totals": ("total", "q1"),
    "team_totals": ("team_total", "game"),
    "first_half_team_totals": ("team_total", "1h"),
    "points": ("player_points", "game"),
    "rebounds": ("player_rebounds", "game"),
    "assists": ("player_assists", "game"),
    "threes": ("player_threes", "game"),
    "steals": ("player_steals", "game"),
    "blocks": ("player_blocks", "game"),
}


def _list(x) -> list:
    if isinstance(x, list):
        return x
    try:
        return json.loads(x) if x else []
    except (TypeError, ValueError):
        return []


def _f(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _quotes(m: dict) -> tuple[dict, dict]:
    bid, ask = _f(m.get("bestBid")), _f(m.get("bestAsk"))
    bid = bid if bid and bid > 0 else None
    ask = ask if ask and 0 < ask < 1 else None
    prices = [_f(p) for p in _list(m.get("outcomePrices"))]

    def q(b, a, fallback):
        mid = (b + a) / 2 if b is not None and a is not None else None
        return dict(prob_bid=b, prob_ask=a, prob_mid=mid,
                    price_decimal=(1 / a) if a else None, extra={"display_price": fallback})

    q0 = q(bid, ask, prices[0] if prices else None)
    q1 = q(1 - ask if ask else None, 1 - bid if bid else None, prices[1] if len(prices) > 1 else None)
    return q0, q1


def parse(league: str, events: list[dict], ts: dt.datetime) -> list[PriceRow]:
    sport, _ = LEAGUES[league]
    rows: list[PriceRow] = []
    for ev in events:
        title = re.sub(r"\s+-\s+.*$", "", ev.get("title", ""))  # "A vs. B - More Markets" -> "A vs. B"
        parts = re.split(r"\s+vs\.?\s+", title)
        if len(parts) != 2:
            continue
        ta, tb = parts[0].strip(), parts[1].strip()
        mk0 = next(iter(ev.get("markets", [])), {})
        start = parse_ts(mk0.get("gameStartTime")) or parse_ts(ev.get("endDate"))
        if start and start <= ts:
            continue
        key = event_key(league, start, ta, tb)
        for m in ev.get("markets", []):
            t = TYPES.get(m.get("sportsMarketType"))
            if not t or m.get("closed") or m.get("active") is False:
                continue
            market, period = t
            outs = _list(m.get("outcomes"))
            if len(outs) != 2:
                continue
            q0, q1 = _quotes(m)
            line = _f(m.get("line"))
            common = dict(ts=ts, source="polymarket", book="polymarket", sport=sport, league=league,
                          event_key=key, source_event_id=str(ev.get("id")), start_time=start, home=None,
                          away=None, market=market, period=period, volume=_f(m.get("liquidityNum")),
                          source_market_id=str(m.get("id")))
            if market == "moneyline":
                if {o.lower() for o in outs} == {"yes", "no"}:
                    continue  # soccer-style "Will X win?" 3-way legs: handled by the fair engine later
                for o, q in zip(outs, (q0, q1), strict=True):
                    rows.append(PriceRow(**common, selection=teams.canon(league, o), **q))
            elif market == "spread" and line is not None:
                # line applies to outcome[0]; outcome[1] gets the opposite
                for o, q, ln in zip(outs, (q0, q1), (line, -line), strict=True):
                    rows.append(PriceRow(**common, selection=teams.canon(league, o), line=ln, **q))
            elif market == "total" and line is not None:
                for o, q in zip(outs, (q0, q1), strict=True):
                    rows.append(PriceRow(**common, selection=o.lower(), line=line, **q))
            elif market == "team_total" and line is not None:
                team = re.split(r"\s+(?:1H\s+)?Team Total", m.get("question", ""))[0]
                for o, q in zip(outs, (q0, q1), strict=True):
                    rows.append(PriceRow(**common, selection=o.lower(), participant=teams.canon(league, team),
                                         line=line, **q))
            elif market.startswith("player_") and line is not None:
                player = m.get("question", "").split(":")[0].strip()
                for sel, q in zip(("over", "under"), (q0, q1), strict=True):  # outcomes are Yes/No; Yes = over
                    rows.append(PriceRow(**common, selection=sel, participant=player, line=line, **q))
    return rows


@register
class PolymarketAdapter:
    name = "polymarket"
    leagues = LEAGUES

    def __init__(self, client: PoliteClient | None = None):
        self.client = client or PoliteClient(min_interval=0.5)

    def fetch(self, league: str, **kwargs) -> list[PriceRow]:
        _, series_id = LEAGUES[league]
        ts = utcnow()
        events: list[dict] = []
        offset = 0
        while True:
            batch = self.client.get_json(f"{BASE}/events", params={
                "series_id": series_id, "closed": "false", "limit": 50, "offset": offset,
                "end_date_min": ts.strftime("%Y-%m-%dT%H:%M:%SZ"), "order": "endDate", "ascending": "true"})
            events += batch
            if len(batch) < 50 or offset >= 500:
                break
            offset += 50
        return parse(league, events, ts)
