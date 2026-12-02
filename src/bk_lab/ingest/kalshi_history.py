"""Kalshi price history (public, unauthenticated) for backtests: settled NBA markets + 1-minute candlesticks.

  GET /markets?series_ticker=KXNBAGAME&status=settled&min_close_ts&max_close_ts   find a day's markets
  GET /events/{event_ticker}?with_nested_markets=true                             all ladders of one game
  GET /series/{series}/markets/{ticker}/candlesticks?start_ts&end_ts&period_interval=1|60|1440
      (falls back to /historical/markets/{ticker}/candlesticks on 404, for archived markets)
Candles carry yes_bid / yes_ask / trade-price OHLC per period, volume and open interest. We use the bid/ask close
(mid) because thin props often have no trade in a given minute. Every response is cached on disk
(data/cache/kalshi_history/), so re-running a backtest makes no new requests. Polite: ~2 req/s max.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import httpx

from bk_lab import config, teams
from bk_lab.ingest.http import PoliteClient

BASE = "https://api.elections.kalshi.com/trade-api/v2"
PROP_SERIES = {"player_points": "KXNBAPTS", "player_rebounds": "KXNBAREB", "player_assists": "KXNBAAST",
               "player_threes": "KXNBA3PT"}

DDL = """CREATE TABLE IF NOT EXISTS kalshi_candles (
    ticker VARCHAR, ts TIMESTAMPTZ, bid DOUBLE, ask DOUBLE, mid DOUBLE, price DOUBLE, volume DOUBLE,
    open_interest DOUBLE, period_min INTEGER, PRIMARY KEY (ticker, ts, period_min))"""


@dataclass
class Candle:
    ts: dt.datetime  # end of period (UTC)
    bid: float | None
    ask: float | None
    price: float | None
    volume: float | None
    open_interest: float | None

    @property
    def mid(self) -> float | None:
        if self.bid is not None and self.ask is not None and self.ask > 0:
            return (self.bid + self.ask) / 2
        return self.price


def _f(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_candles(data: dict) -> list[Candle]:
    out = []
    for c in data.get("candlesticks", []):
        out.append(Candle(
            dt.datetime.fromtimestamp(int(c["end_period_ts"]), dt.UTC),
            _f((c.get("yes_bid") or {}).get("close_dollars")), _f((c.get("yes_ask") or {}).get("close_dollars")),
            _f((c.get("price") or {}).get("close_dollars")), _f(c.get("volume_fp")), _f(c.get("open_interest_fp"))))
    return out


class KalshiHistory:
    def __init__(self, client: PoliteClient | None = None, cache_dir: Path | None = None):
        self.client = client or PoliteClient(min_interval=0.5)
        self.cache = cache_dir or config.load().db_path.parent / "cache" / "kalshi_history"
        self.cache.mkdir(parents=True, exist_ok=True)

    def _get(self, path: str, params: dict | None = None, allow_404: bool = False) -> dict | None:
        key = hashlib.sha1(json.dumps([path, params or {}], sort_keys=True).encode()).hexdigest()[:20]
        f = self.cache / f"{key}.json"
        if f.exists():
            d = json.loads(f.read_text())
            return None if d == {"__404__": True} else d
        try:
            d = self.client.get_json(f"{BASE}{path}", params=params)
        except httpx.HTTPStatusError as e:
            if allow_404 and e.response.status_code == 404:
                f.write_text(json.dumps({"__404__": True}))
                return None
            raise
        f.write_text(json.dumps(d))
        return d

    def settled_markets(self, series: str, day_start: dt.datetime, day_end: dt.datetime) -> list[dict]:
        out, cursor = [], None
        for _ in range(20):
            params = {"series_ticker": series, "status": "settled", "limit": 1000,
                      "min_close_ts": int(day_start.timestamp()), "max_close_ts": int(day_end.timestamp())}
            if cursor:
                params["cursor"] = cursor
            d = self._get("/markets", params) or {}
            out += d.get("markets", [])
            cursor = d.get("cursor")
            if not cursor:
                break
        return out

    def event(self, event_ticker: str) -> dict | None:
        d = self._get(f"/events/{event_ticker}", {"with_nested_markets": "true"}, allow_404=True)
        if not d:
            return None
        ev = d.get("event", d)
        if "markets" not in ev and "markets" in d:
            ev["markets"] = d["markets"]
        return ev

    def candles(self, series: str, ticker: str, start: dt.datetime, end: dt.datetime, period_min: int = 1
                ) -> list[Candle]:
        params = {"start_ts": int(start.timestamp()), "end_ts": int(end.timestamp()), "period_interval": period_min}
        d = self._get(f"/series/{series}/markets/{ticker}/candlesticks", params, allow_404=True)
        if d is None:
            d = self._get(f"/historical/markets/{ticker}/candlesticks", params, allow_404=True)
        return parse_candles(d or {})

    def game_event_ticker(self, game_date: dt.date, team_a: str, team_b: str) -> str | None:
        """KXNBAGAME event ticker for a game on `game_date` (ET) between two team codes."""
        lo = dt.datetime.combine(game_date, dt.time(12), dt.UTC)
        mk = self.settled_markets("KXNBAGAME", lo, lo + dt.timedelta(hours=36))
        want = {team_a, team_b}
        for m in mk:
            et = m.get("event_ticker", "")
            sub = m.get("yes_sub_title") or ""
            code = m["ticker"].rsplit("-", 1)[-1]
            c = teams.canon("nba", code) if teams.is_known("nba", code) else teams.canon("nba", sub)
            if c in want and et.split("-")[1].startswith(game_date.strftime("%y%b%d").upper()):
                return et
        return None


def store(con, ticker: str, candles: list[Candle], period_min: int = 1) -> int:
    con.execute(DDL)
    rows = [(ticker, c.ts, c.bid, c.ask, c.mid, c.price, c.volume, c.open_interest, period_min) for c in candles]
    if rows:
        con.executemany("INSERT INTO kalshi_candles VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING", rows)
    return len(rows)
