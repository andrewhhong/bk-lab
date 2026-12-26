"""DuckDB storage: schema, connection and writers."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from pathlib import Path

import duckdb

from bk_lab.ingest.base import COLUMNS, PriceRow

SCHEMA = """
CREATE TABLE IF NOT EXISTS odds_snapshots (
    ts               TIMESTAMPTZ NOT NULL,
    source           VARCHAR NOT NULL,
    book             VARCHAR NOT NULL,
    sport            VARCHAR,
    league           VARCHAR NOT NULL,
    event_key        VARCHAR NOT NULL,
    source_event_id  VARCHAR,
    start_time       TIMESTAMPTZ,
    home             VARCHAR,
    away             VARCHAR,
    market           VARCHAR NOT NULL,
    period           VARCHAR NOT NULL,
    selection        VARCHAR NOT NULL,
    participant      VARCHAR,
    line             DOUBLE,
    price_decimal    DOUBLE,
    prob_bid         DOUBLE,
    prob_ask         DOUBLE,
    prob_mid         DOUBLE,
    max_stake        DOUBLE,
    volume           DOUBLE,
    is_alternate     BOOLEAN DEFAULT FALSE,
    price_kind       VARCHAR DEFAULT 'live',
    source_market_id VARCHAR
);
CREATE INDEX IF NOT EXISTS idx_snap_event ON odds_snapshots(event_key, market, ts);

CREATE TABLE IF NOT EXISTS events (
    event_key       VARCHAR NOT NULL,
    source          VARCHAR NOT NULL,
    source_event_id VARCHAR NOT NULL,
    sport           VARCHAR,
    league          VARCHAR,
    start_time      TIMESTAMPTZ,
    home            VARCHAR,
    away            VARCHAR,
    home_code       VARCHAR,
    away_code       VARCHAR,
    state           VARCHAR,
    status_detail   VARCHAR,
    home_score      DOUBLE,
    away_score      DOUBLE,
    updated_at      TIMESTAMPTZ,
    PRIMARY KEY (source, source_event_id)
);

CREATE TABLE IF NOT EXISTS event_map (
    league VARCHAR, source_key VARCHAR, canonical_key VARCHAR, score DOUBLE, method VARCHAR,
    PRIMARY KEY (league, source_key)
);

CREATE TABLE IF NOT EXISTS snapshot_runs (
    ts      TIMESTAMPTZ NOT NULL,
    source  VARCHAR NOT NULL,
    league  VARCHAR NOT NULL,
    n_rows  INTEGER,
    ok      BOOLEAN,
    error   VARCHAR,
    seconds DOUBLE
);

CREATE TABLE IF NOT EXISTS bet_log (
    bet_id           VARCHAR PRIMARY KEY,
    placed_at        TIMESTAMPTZ,
    sport            VARCHAR,
    league           VARCHAR,
    event            VARCHAR,
    market           VARCHAR,
    selection        VARCHAR,
    line             DOUBLE,
    price_taken      DOUBLE,       -- decimal odds
    price_american   DOUBLE,
    stake            DOUBLE,
    fair_prob_at_bet DOUBLE,       -- estimate
    fair_source      VARCHAR,
    close_fair_prob  DOUBLE,       -- estimate (no-vig sharp close)
    clv              DOUBLE,
    result           VARCHAR,      -- win | loss | push | pending | cashout | void
    pnl              DOUBLE,
    notes            VARCHAR,
    book             VARCHAR DEFAULT 'retail',
    bet_type         VARCHAR,      -- straight | parlay | sgp | boost ...
    boost_pct        DOUBLE,
    event_key        VARCHAR,      -- link to odds_snapshots/events when matched
    strategy         VARCHAR,      -- which lab strategy flagged it (if any)
    source_file      VARCHAR,
    imported_at      TIMESTAMPTZ,
    period           VARCHAR,
    participant      VARCHAR,
    selection_code   VARCHAR,      -- normalized selection (team code / over / under) for CLV linking
    clv_pp           DOUBLE,
    close_quality    VARCHAR,
    close_basis      VARCHAR
);

-- Every edge the lab flags, bet or not (paper-trade log; brief M6). CLV/settlement treat it like bet_log.
CREATE TABLE IF NOT EXISTS paper_trades (
    trade_id         VARCHAR PRIMARY KEY,
    flagged_at       TIMESTAMPTZ NOT NULL,
    strategy         VARCHAR NOT NULL,
    league           VARCHAR,
    event_key        VARCHAR NOT NULL,
    market           VARCHAR NOT NULL,
    period           VARCHAR DEFAULT 'game',
    participant      VARCHAR,
    selection_code   VARCHAR NOT NULL,
    line             DOUBLE,
    book             VARCHAR DEFAULT 'retail',
    price_taken      DOUBLE NOT NULL,   -- decimal price at flag time (what we could have taken)
    fair_prob_at_bet DOUBLE,            -- estimate
    fair_source      VARCHAR,
    edge             DOUBLE,
    stake            DOUBLE,            -- suggested stake (sizing module)
    bet_id           VARCHAR,           -- set if actually bet
    close_fair_prob  DOUBLE,
    clv              DOUBLE,
    clv_pp           DOUBLE,
    close_quality    VARCHAR,
    close_basis      VARCHAR,
    result           VARCHAR DEFAULT 'pending',
    pnl              DOUBLE,
    notes            VARCHAR
);

CREATE TABLE IF NOT EXISTS alerts (
    alert_id VARCHAR PRIMARY KEY, created_at TIMESTAMPTZ, kind VARCHAR, event_key VARCHAR, edge DOUBLE,
    payload VARCHAR
);

-- No-vig consensus at game start, per selection/line (ESTIMATES). Basis for CLV.
CREATE TABLE IF NOT EXISTS closes (
    event_key     VARCHAR NOT NULL,
    market        VARCHAR NOT NULL,
    period        VARCHAR NOT NULL,
    participant   VARCHAR NOT NULL DEFAULT '',
    selection     VARCHAR NOT NULL,
    line          DOUBLE,
    line_key      DOUBLE,
    fav           VARCHAR,
    fair_prob     DOUBLE NOT NULL,
    books         VARCHAR,       -- JSON: [{book, weight, prob}]
    has_pinnacle  BOOLEAN,
    exch_weight   DOUBLE,
    quality       VARCHAR,       -- sharp | exchange | thin
    input_ts      TIMESTAMPTZ,   -- newest input price used
    start_time    TIMESTAMPTZ,
    captured_at   TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_closes ON closes(event_key, market, period, participant, selection, line);
"""


MIGRATIONS = [
    "ALTER TABLE bet_log ADD COLUMN IF NOT EXISTS period VARCHAR",
    "ALTER TABLE bet_log ADD COLUMN IF NOT EXISTS participant VARCHAR",
    "ALTER TABLE bet_log ADD COLUMN IF NOT EXISTS selection_code VARCHAR",
    "ALTER TABLE bet_log ADD COLUMN IF NOT EXISTS clv_pp DOUBLE",
    "ALTER TABLE bet_log ADD COLUMN IF NOT EXISTS close_quality VARCHAR",
    "ALTER TABLE bet_log ADD COLUMN IF NOT EXISTS close_basis VARCHAR",
    # EV-bar bookkeeping (docs/status/2026-12-25-profitability-upgrades.md). All additive: existing rows keep every
    # value and read NULL here.
    # start_time: the event's start as known at the flag
    "ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS start_time TIMESTAMPTZ",
    # EV at the flagged price with every sportsbook in the fair de-vigged by one method (scan/bars.py); NULL when
    # that fair could not be built (model fairs). Shin equals additive on two-way markets.
    "ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS ev_mult DOUBLE",
    "ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS ev_power DOUBLE",
    "ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS ev_shin DOUBLE",
    # why a pick at/above the watch floor was not an edge when flagged (bars.HOLDS); NULL for edges / pilot picks
    "ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS hold_reason VARCHAR",
    "ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS pilot VARCHAR",  # pilot cohort tag, e.g. kalshi_exact_100
]


def connect(path: Path | str) -> duckdb.DuckDBPyConnection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute("SET TimeZone='UTC'")
    con.execute(SCHEMA)
    for m in MIGRATIONS:
        con.execute(m)
    return con


def backfill_start_times(con: duckdb.DuckDBPyConnection) -> int:
    """Fill paper_trades.start_time for rows logged before the column existed, from the snapshots of the same event
    (the sharp anchor's start when there is one). Only NULLs are written, so it is safe to re-run. Returns rows filled."""
    n = con.execute("""
        WITH starts AS (
            SELECT event_key, coalesce(min(start_time) FILTER (WHERE source = 'pinnacle'), min(start_time)) AS st
            FROM odds_snapshots WHERE start_time IS NOT NULL GROUP BY 1)
        UPDATE paper_trades SET start_time = starts.st FROM starts
        WHERE paper_trades.start_time IS NULL AND paper_trades.event_key = starts.event_key
        RETURNING 1""").fetchall()
    return len(n)


def insert_prices(con: duckdb.DuckDBPyConnection, rows: Iterable[PriceRow]) -> int:
    recs = [tuple(r.as_record()[c] for c in COLUMNS) for r in rows]
    if not recs:
        return 0
    cols = ", ".join(COLUMNS)
    ph = ", ".join("?" for _ in COLUMNS)
    con.executemany(f"INSERT INTO odds_snapshots ({cols}) VALUES ({ph})", recs)
    return len(recs)


def upsert_events(con: duckdb.DuckDBPyConnection, events: Iterable) -> int:
    n = 0
    for e in events:
        con.execute(
            """INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT (source, source_event_id) DO UPDATE SET
                 event_key=excluded.event_key, start_time=excluded.start_time, state=excluded.state,
                 status_detail=excluded.status_detail, home_score=excluded.home_score,
                 away_score=excluded.away_score, updated_at=excluded.updated_at""",
            [e.event_key, e.source, e.source_event_id, e.sport, e.league, e.start_time, e.home, e.away,
             e.home_code, e.away_code, e.state, e.status_detail, e.home_score, e.away_score, e.updated_at],
        )
        n += 1
    return n


def log_run(con, source: str, league: str, n_rows: int, ok: bool, error: str | None, seconds: float) -> None:
    con.execute("INSERT INTO snapshot_runs VALUES (?,?,?,?,?,?,?)",
                [dt.datetime.now(dt.UTC), source, league, n_rows, ok, error, seconds])
