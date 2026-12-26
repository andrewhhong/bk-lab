# 2026-12-25: EV bars, holds and bookkeeping

The edge scanner judges every pick against an EV bar for its class, on the weakest of three EV estimates, and holds
a pick at the watch tier when a rule says the edge is probably not real. Every threshold is config (`[scan]`,
`[scan.sweeps.*]` and `[kalshi_pilot]` in `config/lab.toml`; the shipped values are in
[`config/lab.example.toml`](../../config/lab.example.toml)). The rules came out of a review of the lab's own paper
trades by closing-line value. Treat the numbers as starting points and re-check them against your own CLV.

Everything here is analysis. A pick that clears its bar is still an estimate, and nothing in the lab places a bet.

## EV bars by pick class

Code: `src/bk_lab/scan/bars.py`. A pick must clear the highest bar that applies to it.

| class | config key | bar |
|---|---|---|
| core: near-even and favourite straights | `min_edge` | 2.0% |
| prop Under on a sharp (Pinnacle) fair | `prop_under_min_edge` | 1.5% |
| longshot: price above `longshot_decimal` (2.20, +120) | `longshot_min_edge` | 3.25% |
| prop Over | `prop_over_min_edge` | 5.0% |
| team-total Under | `team_total_under_min_edge` | 5.0% |
| boost / promo | `boost_min_edge` | 3.25% |

`max_decimal` (+200) still caps longshots: nothing above it is flagged at any EV.

## Dual de-vig gate

`dual_devig` (on). The bar is judged on `min(consensus EV, EV_power, EV_multiplicative)`. The fair lines are rebuilt
once per de-vig method from the same rows, so the EVs differ only by method. A method that cannot price the
selection is left out of the minimum instead of failing the pick. Exchange mids are not de-vigged, so an
exchange-only fair has the same EV under every method.

## Holds

A pick at or above the watch floor (`watch_min_edge`) that fails a rule stays on the watchlist with a reason. It is
paper-logged as `edge_watch`, so its CLV can show what the rule cost or saved, and it is never alerted. One reason
is recorded per pick, the first that applies:

| `hold_reason` | meaning |
|---|---|
| `below_bar` | consensus EV is under the class bar |
| `devig_disagree` | consensus EV clears the bar; the weakest de-vig method does not |
| `exchange_only` | no sharp-book price behind the fair, while `edge_requires_sharp` is true |
| `scorer_paused` | yes-only scorer prop (anytime touchdown / goalscorer) while `enable_scorer_props` is false |
| `injury_news` | NBA prop in a game with material injury news in the last `injury_news_guard_min` (40) minutes |
| `sweep_deferred` | clears its class bar, not the open sweep's floor |

`edge_requires_sharp` is **false** by default: a fair built only from liquid exchange prices can still be an edge,
as before. Set it to true to hold those picks.

## Sweep windows

`[scan.sweeps.<name>]` is a daily time-of-day window with its own EV floor. Times are America/New_York wall-clock
(`"HH:MM"`, start inclusive, end exclusive), so the window follows daylight saving; a window whose start is after
its end wraps midnight. While a sweep is open a pick needs `max(class bar, sweep floor)`.

The example config ships one sweep, `morning`: 05:00 to 16:00 ET with a 3.25% floor. Straights between 2.0% and
3.25% are deferred through the morning and afternoon; from 16:00 ET the window is closed and they become edges if
the price still holds. A 5% class (prop Overs, team-total Unders) keeps its 5% bar all day. The code default is no
sweeps, so a `lab.toml` without the table judges every hour on the class bars alone.

## `injury_latency` retired

`enable_injury_latency` (off). Model fairs right after injury news did not hold up against the close. The injury
pipeline still records status changes, teammate projections and the repricing-latency log, and the feed's
`injuries[]` is unchanged. With the flag off it logs no paper trades, its alerts are marked context only, and
`injury_latency` rows are left out of the feed's `suggestions`. With the flag on, a pick must clear the same class
bar as a scanner pick.

## Injury-news guard

`injury_news_guard_min` (40; 0 turns it off). A sharp prop line needs time to reprice after news, so an edge against
it in that window is usually a stale fair. `nba_injuries.recent_news` returns the material changes inside the
window, point in time: a status moving into or out of Out / Doubtful / Questionable, or an operator note. The guard
covers every prop in that game, both teams; game lines are not held. A report change is matched on its game date. A
note has no game date, so it covers every game of its team in the scan horizon. NBA only, because the injury feed is.

## Scorer props paused

`enable_scorer_props` (off). The "yes" side of the markets in `scorer_markets` (`player_touchdowns`,
`player_goals`) is paper-only: logged as `edge_watch` with `scorer_paused`, never alerted. The "no" side and other
props are judged normally.

## Kalshi-exact pilot

`[kalshi_pilot]` (**off** by default). The pilot tests whether a fair priced off Kalshi alone is good enough to act
on. When on, a pick held as `exchange_only` whose fair is Kalshi's price at the exact line (not interpolated), with
EV at or above 3.25% and a price at or below 2.20 (+120), is logged under its own strategy `kalshi_exact_pilot`
(ids `kp_`) with `pilot = "kalshi_exact_100"` at a flat stake. It is kept apart from `edge_scan` so its CLV can be
read on its own, and it does not count against the daily alert cap. The cohort stops at `max_picks` (100) distinct
picks; later ones go back to the watchlist. Scope is `leagues` and `markets` in config (NBA spreads and totals).

The pilot lifts the exchange-only hold and no other: a pick an open sweep, the injury-news guard or the scorer
pause would hold anyway stays on the watchlist. Because it works by lifting that hold, it has picks to tag only
while `scan.edge_requires_sharp` is true.

## Bookkeeping

- `paper_trades` gains `start_time`, `ev_mult`, `ev_power`, `ev_shin`, `hold_reason` and `pilot`, each by
  `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`. Nothing is dropped or rewritten; old rows read NULL.
- `start_time` is the event's start as known when the pick was flagged. `bk backfill-start-times` fills old rows
  from the stored snapshots and only touches rows where the column is NULL.
- The three EVs are logged per paper trade. On a two-way market Shin and additive de-vig give the same
  probabilities, so `ev_shin` is also the additive EV there. A model fair has no de-vig behind it, so they are NULL.
- `backtest_trades` (the replay) gains the same `start_time` and EV columns.
- `bk scan` prints how many picks each rule held, and `bk boost` says when a +EV boost is under the boost bar.

## Feed

The feed schema is unchanged. See [docs/feed.md](../feed.md#ranking-and-tiers).

## Known limits

- A paper row is written once per line, price and day. A pick flagged as an edge keeps that row if a later scan
  holds it (for example after injury news), and the feed keeps listing the earlier row until the price moves, the
  game starts or it ages out. The hold applies to what each scan flags.
- `hold_reason` is in `paper_trades` only; the feed shows a held pick as a `watch` row without the reason.
- The pilot cap counts tagged picks, not bets: the lab cannot see what was placed.
- The morning sweep hours are a first setting, not a measured one.
