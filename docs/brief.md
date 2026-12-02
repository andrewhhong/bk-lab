# bk-lab brief

## Context
The original brief assumed small units at a single retail book. An early manual scan found one +2% edge and it moved within 30 minutes. Our current method: fair line = Pinnacle no-vig (plus other books), bet when retail beats it by about 2%+. Goal: build the infrastructure to find, validate and size real edges, and to measure whether they're real.

Design decisions already made: fair share of compute alongside other projects; **free data sources now**, ingest pluggable for a paid API later; no fixed bankroll: use existing $5-10 units with **1/4 Kelly, $5 floor, cap set later** (make the cap a config value); protect the retail account: small stakes, mix of boosts and recreational bets, never snipe stale lines in bulk.

## Evidence summary (from the research survey; see docs/research/ to extend)
Ranked by evidence x feasibility for a small retail-only account:
1. Fair line from sharp no-vig prices + CLV tracking. Strong (Buchdahl Wisdom of the Crowd; football-data.co.uk; arXiv 1710.02824 Kaunitz et al. +6.2% over 672 real bets, then limited).
2. Better prop fair-line using exchanges (Kalshi, Polymarket) and an "over tax" correction: retail prop overs hit ~1.4 pts below no-vig; CLV on retail overs only ~33% real vs ~95% for unders (upside.tools, vendor data, medium evidence). https://upside.tools/research/beat-closing-line-still-losing
3. Promo/boost EV. Boosted decimal = 1+(d-1)(1+boost%); EV = p*d_boost - 1 against the sharp fair price. Math is sound; volume limited.
4. Injury-news latency on props (minutes/usage redistribution). Plausible, medium evidence, likely our best own edge.
5. Stale lines/steam: medium evidence (Simon 2024 Mgmt Sci https://doi.org/10.1287/mnsc.2022.00456); high limit risk. Use as alerts, not bulk sniping.
6. Correlated SGP mispricing: weak/unclear; only with a boost and a correlation-aware price.
7. Kelly: strong in theory; use 1/4 Kelly (Thorp).
8. ML (calibration-first, Walsh & Joshi arXiv 2303.06021 with corrigendum: avg ROI -9.77%; Hubacek et al. decorrelation IJF 2019): use as a filter/ranker only.
9. Elo/Bayesian team models: weak vs closing lines; useful for thin markets (Liiga, NBB, small NCAAB).
10. Rest/travel: real effect, mostly priced in; model feature only.
11. Arbs/middles: very low feasibility on one book; alert-only.
Limits risk: retail limits "odds discrepancy" bettors; reports of limits within weeks at high volume. The account is the scarce resource.

## Build order (strategies)
1. Bet log + CLV tracking.
2. Fair-line engine.
3. Boost scanner.
4. Injury-news prop pipeline.
(Later: calibrated NBA prop model as a filter, 1/4 Kelly sizing.)

## Data sources
Public sources already in use: Pinnacle guest API, ESPN, liiga.fi. A retail book is connected only via a private plugin or file-drop inbox.
Add (free first): Kalshi public read API (rate-limited; back off), Polymarket public market API, official NBA injury report PDFs, `nba_api` for minutes/usage, football-data.co.uk (soccer + Pinnacle closes), Kaggle archives for backtests.
Optional paid later (needs operator approval, do not sign up): The Odds API (~$30-59/mo; historical props from 2023), Unabated API. Keep ingest adapters pluggable.

## Architecture
- Repo: this one. Python + uv, DuckDB file at `data/bk.duckdb` (gitignored).
- `ingest/`: adapters (one interface), normalized schema (event, market, selection, book, price, line, ts).
- `fair/`: vig removal (multiplicative, power, Shin), consensus weighting, over-tax correction, estimate labels.
- `scan/`: edge scanner (+EV vs fair), boost scanner, alerts as JSON/markdown for the operator.
- `models/`: injury/minutes redistribution; later calibrated prop model.
- `backtest/`: point-in-time harness (no look-ahead), paper-trade log of every flagged edge whether bet or not.
- `clv/`: closing-snapshot job at start time, CLV and results reports.
- Scheduled jobs (launchd or cron on your machine, defined in `scripts/`; do not install anything system-wide without telling the operator): odds snapshots every 5-15 min near games, close capture at start, injury poll, nightly CLV report.
- Bet log schema (DuckDB): bet_id, placed_at, sport, league, event, market, selection, line, price_taken, stake, fair_prob_at_bet, fair_source, close_fair_prob, clv, result, pnl, notes. Seed it from the operator's bet history if the operator supplies it (a CSV drop in `data/inbox/`).
- An optional lab-feed snapshot can be pushed to a configured HTTP endpoint (see docs/feed.md).

## Milestones (2 weeks)
- **M1 (days 1-2):** repo/uv/DuckDB scaffold, pluggable ingest interface, snapshot jobs for Pinnacle + Kalshi + Polymarket (+ ESPN schedule), bet-log schema + CSV import, tests.
- **M2 (days 3-5):** fair-line engine: vig-removal methods, consensus weights, over-tax correction, calibration check on collected/historical data. CLI: `fair <event>`.
- **M3 (days 5-6):** CLV pipeline: close capture job, CLV calc vs Pinnacle and exchange closes, nightly report.
- **M4 (days 6-7):** boost scanner: price a boost or SGP boost (inputs: legs, boost %, cap) against the fair line; alert output.
- **M5 (days 8-10):** injury pipeline: NBA injury report ingest + beat-writer notes input, minutes/usage redistribution, prop alerts, retail repricing-latency log (observed from the operator-provided retail prices only).
- **M6 (days 11-12):** backtest harness with point-in-time data + paper-trade log; 1/4 Kelly sizing module with $5 floor, configurable cap.
- **M7 (days 13-14):** dashboard/nightly report, first review: keep/cut each strategy by CLV. Write docs/research/ summaries (Reddit r/sportsbook, r/sportsbetting, r/algobetting; arXiv; Pinnacle/Buchdahl/Unabated).

## Success metrics
- Primary: average no-vig CLV vs a sharp close (exchange close for props), per strategy.
- Target: positive average CLV with t-stat >= 2 after ~300 bets per strategy; >55% of bets beating the close.
- P&L only a secondary check until 1,000+ bets. A real 3% edge is still behind ~17% of the time after 1,000 bets.
- Also track: realized vs expected results, edge captured (price flagged vs price got), limit/rejection rate.
- Report sample sizes and confidence with every claim. Label estimates as estimates.

## When to stop and ask the operator
Only real product decisions: paid data, anything touching accounts or money, scope tradeoffs, taste questions. State the question and the options clearly, with your recommendation.
