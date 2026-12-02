"""Pluggable ingest interface.

Every source (free or, later, paid such as The Odds API) is an adapter with one method:

    fetch(league: str, **kwargs) -> list[PriceRow]

PriceRow is the normalized schema written to the `odds_snapshots` table. Nothing downstream (fair/, scan/,
clv/) knows which adapter produced a row, so adding a source means writing one adapter and registering it.

Normalized vocabulary
---------------------
market     moneyline | spread | total | team_total | player_<stat> (points, rebounds, assists, threes, pra, ...)
period     game | 1h | 2h | q1..q4 | p1..p3      ("game" = the market's full-game settlement as the source defines it)
selection  team code (moneyline/spread), "draw", "over"/"under" (totals, team totals, props)
participant team code for team_total, player name for props, else None
line       handicap from the selection's perspective (-7.5 for the favourite) or the total/prop line
prices     price_decimal: decimal odds to back the selection (sportsbooks: the posted price;
           exchanges: 1/ask, i.e. the price you'd pay, before fees). prob_bid/prob_ask/prob_mid are exchange
           quotes in probability units (None for sportsbooks).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable
from zoneinfo import ZoneInfo

from bk_lab import teams

ET = ZoneInfo("America/New_York")


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def parse_ts(s: str | None) -> dt.datetime | None:
    """Parse the ISO-ish timestamps the sources emit ('2026-12-03T03:40:00Z', '...+00', '2026-12-03T00:00Z')."""
    if not s:
        return None
    s = s.strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    elif s.endswith("+00"):
        s += ":00"
    t = dt.datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=dt.UTC)


def event_key(
    league: str, start: dt.datetime | dt.date | None, team_a: str | None, team_b: str | None
) -> str:
    """Source-independent event id: league:ET-date:teamA~teamB (team codes sorted, so order doesn't matter).

    Sorting avoids depending on each source's home/away ordering (Kalshi and Polymarket titles differ).
    The ET calendar date works for US sports and European daytime kickoffs.
    """
    if isinstance(start, dt.datetime):
        day = start.astimezone(ET).date().isoformat()
    elif isinstance(start, dt.date):
        day = start.isoformat()
    else:
        day = "nodate"
    a, b = sorted([teams.canon(league, team_a) or "?", teams.canon(league, team_b) or "?"])
    return f"{league.lower()}:{day}:{a}~{b}"


@dataclass(slots=True)
class PriceRow:
    ts: dt.datetime
    source: str  # adapter name, e.g. "pinnacle", "kalshi", "espn"
    book: str  # who quotes the price: "pinnacle", "kalshi", "polymarket", "retail"
    sport: str
    league: str
    event_key: str
    source_event_id: str
    start_time: dt.datetime | None
    home: str | None
    away: str | None
    market: str
    period: str
    selection: str
    participant: str | None = None
    line: float | None = None
    price_decimal: float | None = None
    prob_bid: float | None = None
    prob_ask: float | None = None
    prob_mid: float | None = None
    max_stake: float | None = None  # sportsbook limit if published
    volume: float | None = None  # exchange liquidity/volume indicator if published
    is_alternate: bool = False
    price_kind: str = "live"  # live | open | close (e.g. ESPN reports retail open and close lines)
    source_market_id: str | None = None
    extra: dict = field(default_factory=dict)

    def as_record(self) -> dict:
        d = dataclasses.asdict(self)
        d.pop("extra")
        return d


COLUMNS = [f.name for f in dataclasses.fields(PriceRow) if f.name != "extra"]


@runtime_checkable
class Adapter(Protocol):
    name: str
    leagues: dict[str, object]  # supported league codes -> source-specific config

    def fetch(self, league: str, **kwargs) -> list[PriceRow]: ...


_REGISTRY: dict[str, type] = {}


def register(cls: type) -> type:
    _REGISTRY[cls.name] = cls
    return cls


def get_adapter(name: str, **kwargs) -> Adapter:
    from bk_lab import ingest  # noqa: F401  (ensures adapters are imported/registered)

    if name not in _REGISTRY:
        raise KeyError(f"unknown adapter {name!r}; known: {sorted(_REGISTRY)}")
    return _REGISTRY[name](**kwargs)


def adapters() -> list[str]:
    from bk_lab import ingest  # noqa: F401

    return sorted(_REGISTRY)
