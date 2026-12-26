# Lab feed (`data/feed/lab.json`) → dashboard / feed consumer

A read-only snapshot of what the lab currently sees, for a dashboard (a read-only "Lab" view) served by your own backend. **The contract is [`schemas/lab-feed.v1.json`](../schemas/lab-feed.v1.json)**, and that file is the
source of truth. This page explains it; if the two ever disagree, the schema wins.

## Contract rules
- JSON Schema draft 2020-12. Field names are **camelCase** (the endpoint spec) and stable. Unknown fields are
  rejected at every level. After go-live, renaming, removing or retyping a field bumps `schemaVersion`, and so does
  adding a field, because unknown fields are rejected. **Pre-go-live amendment (2026-12-02):** v1 gained the
  optional `reason`, `clv[].series`, `ciLowPct` and `ciHighPct` (operator request) before any live push, so it stays v1.
- `schemaVersion: 1`, and `generatedAt` is ISO-8601 UTC (`2026-12-02T20:00:00Z`). The tab shows a stale warning
  when `generatedAt` is more than 30 min old.
- Prices are **American odds as integers** (`-110`, `150`); values strictly between −100 and 100 are invalid.
  `evPct`, `avgClvPct` and `beatClosePct` are **percents** (4.2 means 4.2%).
- Every array is optional and may be empty. Each POST is a **full snapshot** that replaces the previous one;
  max **512KB**.
- Every probability-derived number is an **estimate** (no-vig consensus of sharp books and exchanges; see
  `docs/status/M2.md`).
- The lab validates every write against the schema and refuses to write an invalid or oversized document. The
  previous valid file stays in place and the error goes to the job log as `FEED NOT UPDATED: …`.

## Sections
| key | item | source in the lab |
|---|---|---|
| `suggestions` | `{id, league, game, startsAt?, market, selection, bookPrice, fairPrice, evPct, stake, strategy?, flaggedAt, status, goneAt?, tier?, reason?}` | every edge that clears its EV bar in `paper_trades` from the edge scanner (`edge_scan`), last 24h, ranked by EV (see "Ranking and tiers"); `injury_latency` and `kalshi_exact_pilot` rows only while those are switched on |
| `boosts` | suggestion fields + `boostName`, `originalPrice?` | `bk boost` evaluations with EV at or above `scan.boost_min_edge` (3.25%), last 24h. `bookPrice` is the boosted price, `originalPrice` the pre-boost price |
| `injuries` | `{id, league, player, team, oldStatus, newStatus, changedAt, props[]}`; prop = `{market, line?, bookPriceBefore?, bookPriceNow?, repriced}` | `injury_changes` (official NBA report + operator notes), last 24h. `props` lists affected props we hold retail prices for |
| `clv` | `{strategy, n, avgClvPct, beatClosePct, updatedAt?, ciLowPct?, ciHighPct?, series?: [{date, avgClvPct, n}], kind?}` | one row per strategy **per kind**, never mixed (see "CLV kinds" below); headline sample excludes thin closes |
| `notes` | `{id, title, verdict: keep\|cut\|testing, summary, date}` | `config/feed_notes.json` (strategy notes; edit there) |

Field semantics:
- `id`: stable for the same flagged line across snapshots, so the UI can key rows and track live→gone.
- `game`: `"AWAY @ HOME"` (team codes where known). `selection` is display text that includes the line
  (`"PHI +6.5"`, `"Under 219.5"`, `"Jamal Murray Over 24.5"`). `market` is the lab's code (`moneyline`, `spread`,
  `total`, `team_total`, `player_points`, …).
- `stake`: suggested USD stake, **always within the operator's configured stake band** (the schema enforces 5 ≤ stake ≤ 10).
  1/4 Kelly on the notional bankroll only ranks and chooses within the band.
- `status`: `live` means the flagged retail price is still the latest we hold, recently seen, and the game hasn't
  started. `gone` (with `goneAt`) means retail moved to a worse price, the game started, or the price went unseen for
  over 40 min. Gone items stay in the feed for 24h so the tab can show what was missed.
- `injuries[].oldStatus`: `"Not listed"` when the player wasn't on the previous report. `newStatus` `"Removed"`
  means dropped from the report. `repriced` is true once retail's line or price changed after the news; it's only
  reported for props where the operator's retail drops give us prices.

Drill-down and chart fields (all optional; emitted only when the lab has real data behind them):
- `reason` on suggestions and boosts: `{sharpBook?, sharpPrice?, lineMovement?: [{at, price}], injuryContext?, notes?}`.
  - `sharpBook`: the main sharp source in the fair line (Pinnacle preferred, else the exchange); `consensus` for
    boosts priced from the engine.
  - `sharpPrice`: that source's own quoted price (with vig; exchange = ask) for the same selection at flag time.
  - `lineMovement`: retail price changes for the same line from 6h before the flag to now, oldest first (≤50 points),
    from the ESPN/operator-drop prices we hold.
  - `injuryContext`: the injury change behind an `injury_latency` pick, e.g.
    `"Cade Cunningham (DET) Questionable → Out at 22:30Z; retail price predates the news"`.
  - `notes`: the fair-line basis and quality.
- `clv[].ciLowPct` / `ciHighPct`: 95% CI of `avgClvPct` (mean ± 1.96·sd/√n, the same numbers as the nightly report).
- `clv[].series`: daily (ET date) average CLV and n, oldest first, headline sample only (thin closes excluded),
  last 120 days.

### Ranking and tiers
`suggestions` lists **every** flagged edge that clears its EV bar, not only the ones alerted to the operator.
Alerts stay capped at `scan.max_alerts_per_day` (5) and need the same bar; the feed is the full list. Order:
live before gone, then `evPct` descending (at most 200 rows).

The bar depends on the pick's class (`[scan]` in `config/lab.toml`,
[details](status/2026-12-25-profitability-upgrades.md)): 2% for core straights, 1.5% for prop Unders on a sharp
fair, 3.25% for prices above +120, 5% for prop Overs and team-total Unders. It is judged on the weakest of the
consensus, power and multiplicative de-vig EVs, so `evPct` (the consensus EV) can sit above the bar on a row that
is not an edge.

`tier` is optional and **gated** by `feed.emit_tier` (default `false`, off until your consumer's schema copy accepts it).
With it on:
- every row carries `tier`: `edge` (cleared its EV bar) or `watch`;
- the **watchlist** is added: picks at or above `scan.watch_min_edge` (1%) that are not edges, `strategy`
  `edge_watch`, listed after the live edges. That is the near-edges under their class bar, plus picks that reached
  the bar and failed a rule: de-vig methods disagree, exchange-only fair (when `scan.edge_requires_sharp` is on),
  paused scorer prop, injury news in the last 40 minutes, or deferred by the morning sweep. A held pick is a
  `watch` row whatever its `evPct`. Watch rows are context only: never alerted, and the lab doesn't suggest
  betting them. They're paper-logged so CLV can show whether the bars are in the right place (`clv` row
  `edge_watch`, kind `paper`).

With the flag off, no `tier` field is sent and watch rows are left out.

Strategies that are switched off are left out of `suggestions`:
- `injury_latency` picks are retired (`scan.enable_injury_latency`, default `false`). `injuries[]` still carries
  the status changes;
- while `kalshi_pilot.enabled` is true, Kalshi-exact pilot picks are listed with `strategy` `kalshi_exact_pilot`
  (and `tier` `edge` when tiers are on); they are not counted against the daily alert cap. The pilot is off by
  default.

A row is written once per line and price, so a pick listed as an edge stays listed after a later scan holds it,
until its price moves, the game starts or it ages out.

### CLV kinds
| kind | sample | strategy names today |
|---|---|---|
| `live` | real bets in the bet log, graded vs the no-vig close | `manual (live)`, … |
| `paper` | every lab-flagged edge, tracked without betting (`paper_trades`) | `edge_scan (paper)`, `injury_latency (paper)` |
| `backtest` | historical: the soccer retail-vs-Pinnacle study (edge ≥2%, n = 726, CLV +1.35%, CI +0.28…+2.42%; monthly series by match month), plus the latest replay run per strategy on our own snapshots (`<strategy>_replay`) | `edge_scan (backtest)`, `edge_scan_replay (backtest)` |

`clv[].kind` is in the schema (optional) and is **gated** by `feed.emit_clv_kind` in `config/lab.toml`. It's
**on since 2026-12-02** (enable it once your consumer accepts it); the code default is `false`.
With the flag off, the kind is appended to the strategy name (`"edge_scan (backtest)"`). With it on, rows carry
`"strategy": "edge_scan", "kind": "backtest"`. The soccer backtest row is computed offline from cached
football-data files (`data/results/backtest_clv.json`), refreshed by the nightly `bk report`; feed generation never
downloads anything.

## When it updates
The feed is regenerated after every `bk snapshot` (10 min), `bk close` (5 min), `bk injuries` (15 min), `bk scan`,
`bk boost`, `bk report` and `bk feed`. The scheduled scripts and `bk scan` then call `scripts/push_feed.sh`, so the
push cadence is at least every 5 min (the close job), plus after each scan.

## Pushing: `scripts/push_feed.sh`
`POST <feed.endpoint>` with `Content-Type: application/json`, `Authorization: Bearer <token>` and the file as the body.
Config lives in `[feed]` in `config/lab.toml`:

| key | value |
|---|---|
| `endpoint` | `https://example.com/api/lab` |
| `dry_run` | `false`: **live since 2026-12-02**. `true` appends `?dry=1` (validate only) |
| `token_file` | `~/.config/bk-lab/lab-token.txt`: lab-owned path, placed there by the feed consumer's side (mode 600). Until it exists, each push logs "not configured" and sends nothing |

Before sending, the script re-validates the file against the schema; an off-schema file is **never sent** (the endpoint
422s unknown fields). **Only HTTP 200 counts as success.** Exit codes: `0` HTTP 200 · `2` feed missing, >512KB or
off-schema (not sent) · `3` not configured, token file missing, or mode isn't 600 · `4` HTTP 401 (bad token) ·
`5` HTTP 422 (the server's error list is printed) · `6` any other status or network error.
Every failure prints a loud `!!! LAB FEED PUSH FAILED (<code>): … !!!` line in the job log
(`data/logs/<job>.log`). Every attempt is recorded in `data/feed/push_status.json`, which `bk stats` shows. A
push failure never fails the job itself.

**Token.** The script only *reads* the token file. It never creates or overwrites it, never prints or logs it, and
passes the header through a file descriptor so the token isn't in `argv` or on disk. It refuses to send if the file
isn't mode 600. The feed consumer's side owns the token and puts it at the lab-owned path. The lab never reads any other credential files.

## Fixtures for the frontend's tests
`fixtures/feed/` (all validated in CI, `tests/test_feed_schema.py`):
- `normal.json`: every section populated, including the optional `reason` (sharp book/price, line movement,
  injury context), `clv` CIs and a 3-day `series`: live and gone suggestions, an injury-latency pick, a boost, an
  injury with repriced and not-repriced props, CLV rows, notes.
- `empty.json`: empty slate: empty arrays, one note, and none of the optional drill-down fields.
- `stale.json`: `generatedAt` five hours before the normal fixture's (2026-12-02T18:00Z vs 23:05Z), with only a gone
  suggestion, to exercise the 30-min stale warning.

Check any file locally: `uv run bk feed --check path/to/file.json`.
