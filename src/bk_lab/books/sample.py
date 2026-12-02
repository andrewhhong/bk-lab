"""Example SportsbookAdapter that serves bundled sample data (no network, no real book).

Enabled in config with:

    [books.sample]
    adapter = "sample"
    book = "retail"
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from bk_lab import config
from bk_lab.ingest.base import PriceRow, event_key, parse_ts

SAMPLE = config.ROOT / "fixtures" / "sample_board.json"


class SampleBook:
    name = "sample"
    book = "retail"
    leagues = ("nba",)

    def __init__(self, name: str = "sample", book: str = "retail", path: str | Path | None = None, **kwargs):
        self.name = name
        self.book = book
        p = Path(path) if path else SAMPLE
        self.path = p if p.is_absolute() else config.ROOT / p

    def fetch_board(self, leagues: list[str] | None = None) -> list[PriceRow]:
        data = json.loads(self.path.read_text())
        ts = parse_ts(data.get("ts")) or dt.datetime(2026, 12, 2, 17, 0, tzinfo=dt.UTC)
        rows: list[PriceRow] = []
        for raw in data.get("rows", []):
            league = raw["league"]
            if leagues and league not in leagues:
                continue
            start = parse_ts(raw.get("start_time"))
            rows.append(PriceRow(
                ts=ts, source=self.name, book=self.book, sport=raw.get("sport", "basketball"),
                league=league, event_key=event_key(league, start, raw["away"], raw["home"]),
                source_event_id=raw.get("source_event_id", raw["event"]),
                start_time=start, home=raw["home"], away=raw["away"],
                market=raw["market"], period=raw.get("period", "game"),
                selection=raw["selection"], participant=raw.get("participant"),
                line=raw.get("line"), price_decimal=float(raw["price_decimal"]),
                price_kind=raw.get("price_kind", "current"),
            ))
        return rows
