# Free / public data sources for bk-lab

Researched 2026-12-02. Every endpoint marked **[live-checked]** was called once or a few times from this Mac on 2026-12-02 with no credentials, and it returned HTTP 200 with the payload described. Rate limits come from the provider's own docs unless labelled otherwise. Terms of service change; re-check before scaling up.

## TL;DR for the lab

1. **Kalshi is the best free exchange price for NBA props and game lines.** Base `https://external-api.kalshi.com/trade-api/v2` (the older `https://api.elections.kalshi.com/trade-api/v2` also still answers). No auth needed for market data. There are series for NBA player points/rebounds/assists/threes/PRA, NBA game/spread/total, NHL game/spread/total/points/assists, NCAAB game/spread/total, and the EPL, La Liga, Serie A and UCL. Unauthenticated limits are "separate" and **not published**. Back off on 429 (the response has no `Retry-After`). Market responses are cached, so prices can lag a little.
2. **Polymarket**: Gamma (`https://gamma-api.polymarket.com`) finds the markets and the CLOB (`https://clob.polymarket.com`) gives books and price history. Published IP limits per 10 s: Gamma `/markets` 300, `/events` 500; CLOB `/book` and `/price` 1,500, `/prices-history` 1,000. Over the limit you get throttled (queued), not rejected. Sports series ids: NBA 10345, NHL 10346, CBB 10470, EPL 10188.
3. **ESPN hidden API** gives free scoreboards for NBA, NCAAB, NHL and the major soccer leagues. The NBA scoreboard even includes **the retail book spread, total and moneyline** in `competitions[].odds`, a free second retail reference. ESPN has an NBB league slug, but it returned **0 events** on every date we tried. Do not rely on it for NBB.
4. **football-data.co.uk** CSVs have Pinnacle opening and closing columns (`PSH/PSD/PSA` and `PSCH/PSCD/PSCA`, plus `P>2.5`/`PC>2.5` and `PAHH`/`PCAHH`). This is the cheapest way to calibrate the fair-line engine on soccer.
5. **NBA historical odds**: SBR Online archive (NBA, NHL, NCAAB, seasons 2007-08 to 2022-23, spreads, totals and moneylines) and the Kaggle "NBA Betting Data | October 2007 to June 2026" set. These are good enough for backtesting game lines. There is **no free historical prop-odds archive** that we found.
6. **Liiga**: `https://liiga.fi/api/v2/schedule?tournament=runkosarja&season=2027` returns full schedule and results JSON, including `expectedHomeTeamGoals` / `expectedAwayTeamGoals`, which looks like xG. robots.txt is blank. Note that the season label is the end year.
7. **NBB (Brazil)**: there is no official API. The source is lnb.com.br, whose robots.txt says `Content-Signal: search=yes, ai-train=no, use=reference` and blocks ClaudeBot. The community `nbb-api` PyPI package scrapes it. Use it sparingly and for reference only. NBB stays the thinnest data league.
8. **Pinnacle's official API has been closed to the public since 2025-07-23.** The "guest" web API (`guest.api.arcadia.pinnacle.com/0.1/...`) works only with a key that is embedded in Pinnacle's web app. That key is undocumented and unsupported, and using it is a terms gray area. The operator already uses it. The lab should treat it as fragile and keep the Kalshi/Polymarket closes as a second sharp reference. **Product question for operator:** are we comfortable depending on the guest key long term?

---

## 1. Kalshi (prediction exchange; CFTC-regulated)

- Docs index: https://docs.kalshi.com/llms.txt
- Quick start (market data, no auth): https://docs.kalshi.com/getting_started/quick_start_market_data. It states the base `https://external-api.kalshi.com/trade-api/v2` and says "no authentication headers are needed" for these endpoints.
- Rate limits: https://docs.kalshi.com/getting_started/rate_limits
  - The token-bucket tiers are for authenticated accounts. Basic tier is 200 read tokens/s, and most requests cost 10 tokens, so about 20 req/s.
  - The page says "Unauthenticated public requests are subject to separate limits. ... back off on `429`." **No number is published.** Public endpoints charge the IP's budget first. A 429 carries no `Retry-After` and there is "no penalty or cooldown". Use exponential backoff.
  - Publicly cacheable responses (most market data) carry no rate-limit headers.
  - **Lab policy (our choice, not Kalshi's): at most 2 req/s per IP, cache series and event lists for 1 h, and snapshot open markets every 5-15 min near games.**

### Endpoints [live-checked unless noted]
| Purpose | Path (relative to base) | Notes |
|---|---|---|
| Series list | `GET /series?category=Sports` | Returned 4,348 sports series. Filter by ticker prefix. |
| Series | `GET /series/{series_ticker}` | e.g. `KXNBAPTS` |
| Events | `GET /events?series_ticker=KXNBAGAME&status=open&with_nested_markets=true` | Excludes multivariate (combo) events; those are under `/events/multivariate` |
| Event | `GET /events/{event_ticker}` | e.g. `KXNBAGAME-26DEC02DENPHI` |
| Markets | `GET /markets?series_ticker=KXNBAPTS&status=open&limit=...` (cursor pagination) | Fields include `yes_bid_dollars`, `yes_ask_dollars`, `no_bid_dollars`, `floor_strike`, `volume_fp`, `open_interest_fp`, `rules_primary` |
| Orderbook | `GET /markets/{ticker}/orderbook` | **Bids only** (yes bids and no bids). A yes ask equals 1 minus the best no bid. Arrays are sorted ascending, so the best bid is the last entry. |
| Candlesticks | `GET /series/{series}/markets/{ticker}/candlesticks?start_ts=..&end_ts=..&period_interval=1\|60\|1440` | Timestamps in seconds. At most 5,000 periods per request (about 3.5 days at 1-min). Returns yes_bid/yes_ask OHLC. |
| Historical candles | `GET /historical/markets/{ticker}/candlesticks` | For markets settled before `GET /historical/cutoff` (not live-checked) |
| Trades | `GET /markets/trades` (see docs "Get Trades") / `GET /historical/trades` | Not live-checked |

### Sports series tickers seen 2026-12-02
- NBA: `KXNBAGAME`, `KXNBASPREAD`, `KXNBATOTAL`, `KXNBAPTS`, `KXNBAREB`, `KXNBAAST`, `KXNBA3PT`, `KXNBAPRA`, `KXNBA2QTOTAL`, `KXNBAPTSPRECISE`
- NHL: `KXNHLGAME`, `KXNHLSPREAD`, `KXNHLTOTAL`, `KXNHLPTS`, `KXNHLAST`
- NCAAB (men): `KXNCAAMBGAME`, `KXNCAAMBSPREAD`, `KXNCAAMBTOTAL`
- Soccer: `KXEPLGAME/SPREAD/TOTAL`, `KXLALIGAGAME/SPREAD/TOTAL`, `KXSERIEAGAME/SPREAD/TOTAL`, `KXUCLGAME/SPREAD/TOTAL`
- No Liiga or NBB series found.

**Prop settlement gotcha:** a Kalshi player-prop market's rules say: "If a player is inactive, or active but never takes the court, the market settles to a fair price." the retail book instead **voids** the bet when the selection does not participate (retail house rules, see props doc). Do not grade "player sat" as a loss in backtests. The sports-quant replication (see props-and-injury-latency.md) shows this mistake creating a fake edge.

Example market ticker: `KXNBAPTS-26DEC02ORLDAL-...` (strike 34.5, "Franz Wagner: 35+"). Each Kalshi prop is a ladder of binary thresholds (`floor_strike`), not one over/under line. A fair over/under at retail's line has to be read from the threshold ladder, or interpolated across it.

## 2. Polymarket

- Rate limits: https://docs.polymarket.com/quickstart/introduction/rate-limits
  - Gamma `https://gamma-api.polymarket.com`: `/markets` 300 req/10 s, `/events` 500 req/10 s, combined listing 900 req/10 s.
  - CLOB `https://clob.polymarket.com`: `/book` 1,500 req/10 s, `/price` 1,500 req/10 s, `/prices-history` 1,000 req/10 s.
  - The limits are per IP on sliding windows. Excess requests are throttled (delayed or queued), not rejected.
- Price history: https://docs.polymarket.com/developers/CLOB/timeseries. `GET /prices-history?market=<token_id>&startTs=&endTs=&interval=1m|1h|6h|1d|1w|max&fidelity=<minutes>` returns `{"history":[{"t":unix,"p":price}]}`.

### Endpoints [live-checked]
- Sports registry: `GET https://gamma-api.polymarket.com/sports` returns each league's `series` id and `tags`. Seen: NBA series 10345 (tag 745), NHL 10346 (tag 899), College Basketball 10470, March Madness 39, EPL 10188, LaLiga 10193, Bundesliga 10194, Ligue 1 10195, Serie A 10203, UCL 10204, MLS 10189.
- Games: `GET https://gamma-api.polymarket.com/events?series_id=10345&active=true&closed=false`. Example event slug `nba-chi-cha-2026-11-25`.
- Futures and tags: `GET /events?tag_slug=nba&active=true&closed=false`
- Each market has `clobTokenIds` (a JSON string holding 2 token ids) and `outcomePrices`.
- Book: `GET https://clob.polymarket.com/book?token_id=<id>` (bids and asks with sizes)
- History: `GET https://clob.polymarket.com/prices-history?market=<token_id>&interval=1d&fidelity=60`

Evidence on depth: arXiv 2605.00864 (Cheng, Yang, Zou 2026) rebuilt 75M+ order-book snapshots for 173 NBA games. It found 76.9% of combinatorial arbitrage opportunities were capped at an average executable size of 14.8 shares, so books are thin at the edges. Use mid or last price with care and record the spread. https://arxiv.org/abs/2605.00864

## 3. ESPN "hidden" site API (unofficial, undocumented)

There are no published terms for API use and no published rate limit. Be polite: our choice is at most 1 req/s and caching scoreboards for 60 s. Pattern:
`https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/scoreboard?dates=YYYYMMDD`

[live-checked, all HTTP 200]
| League | Path |
|---|---|
| NBA | `basketball/nba` (also `basketball/nba/injuries`, a JSON injury list with comments) |
| NCAAB men | `basketball/mens-college-basketball` (add `&groups=50&limit=400` for all D-I; 71 games on 2026-12-02) |
| NHL | `hockey/nhl` |
| EPL / La Liga / MLS / Brasileirão | `soccer/eng.1`, `soccer/esp.1`, `soccer/usa.1`, `soccer/bra.1` |
| NBB | `basketball/nbb` resolves (league id 68, "Novo Basquete Brasil") but returned **0 events** for 2026-03-15, 2026-11-20, 2026-11-25, 2026-11-28 and 2026-12-02 |
| Liiga | `hockey/fin.1` returned 400 (not covered) |

The NBA scoreboard `competitions[0].odds[0]` showed `provider.name = "the retail book"`, `details "DET -6.5"`, `overUnder 216.5`, and team moneylines. This is a free, delayed-unknown retail snapshot for main lines that can cross-check the Action Network feed. NCAAB games we sampled had no odds object.

## 4. football-data.co.uk (soccer results + odds CSVs)

- Column notes: https://www.football-data.co.uk/notes.txt
- Example file [live-checked]: https://www.football-data.co.uk/mmz4281/2526/E0.csv (EPL 2025-26; the `mmz4281/{yyYY}/{div}.csv` pattern covers E0-E3, SP1, D1, I1, F1 and more)
- Header we actually saw contains:
  - Pinnacle pre-close 1X2: `PSH, PSD, PSA`. Pinnacle **closing** 1X2: `PSCH, PSCD, PSCA`.
  - Pinnacle O/U 2.5: `P>2.5, P<2.5`; closing `PC>2.5, PC<2.5`.
  - Asian handicap line `AHh` (closing `AHCh`); Pinnacle AH `PAHH, PAHA`; closing `PCAHH, PCAHA`.
  - Market max/avg: `MaxH/D/A`, `AvgH/D/A`, closing `MaxCH/CD/CA`, `AvgCH/CD/CA`. Betfair exchange: `BFEH/D/A` and `BFECH/CD/CA`.
  - Rule from notes.txt: a "C" after the bookmaker code means closing odds. The non-C columns are "pre-closing", collected some time before kickoff. They are **not** a true open.
- Use: calibration of vig-removal methods (multiplicative vs power vs Shin) against outcomes, and CLV-method validation. The Kaunitz et al. strategy was built on exactly this kind of data (see academic doc).

## 5. Historical odds archives (NBA / NHL / NCAAB)

- **Sportsbook Reviews Online archive** [live-checked page]: NBA https://www.sportsbookreviewsonline.com/scoresoddsarchives/nba/nbaoddsarchives.htm, NHL https://www.sportsbookreviewsonline.com/scoresoddsarchives/nhl/nhloddsarchives.htm, NCAAB https://www.sportsbookreviewsonline.com/scoresoddsarchives/ncaabasketball/ncaabasketballoddsarchives.htm. The NBA page lists seasons 2007-08 through 2022-23 (the archive appears to have stopped there). It has opening/closing spreads and totals plus moneylines from a single consensus-type source, not Pinnacle. Check the terms before bulk download.
- **Kaggle "NBA Betting Data | October 2007 to June 2026"** (cviaxmiwnptr) [page title live-checked]: https://www.kaggle.com/datasets/cviaxmiwnptr/nba-betting-data-october-2007-to-june-2024. Its description reads "Scores, point spreads, totals, and other odds from all NBA games." The download needs a Kaggle account, which needs **operator approval** under the no-signups rule.
- Princeton DSS "Historical Sports Odds Database" catalog entry (behind a bot check; contents per search snippet only, NBA 2006-2023 opening/closing spreads and totals): https://dss.princeton.edu/catalog/resource6741
- Paid (do not buy without operator): The Odds API historical (featured markets from mid-2020): https://the-odds-api.com/historical-odds-data/. StatMuse historical NBA odds blog: https://blog.statmuse.com/introducing-statmuse-nba-historical-odds
- **Gap:** we found no free historical **player-prop** odds. For props, the lab must collect its own snapshots (Kalshi candlesticks are the best free retroactive source, and only for markets Kalshi listed).

## 6. Liiga (Finland)

[live-checked] robots.txt is blank ("# blank file required due to error page setup in AWS").
- Schedule/results: `https://liiga.fi/api/v2/schedule?tournament=runkosarja&season=2027` returned 544 games. Fields: `id, homeTeamName, awayTeamName, homeTeamGoals, awayTeamGoals, expectedHomeTeamGoals, expectedAwayTeamGoals, start, ended, finishedType, spectators, iceRink, ...`.
- Full game detail with goal events: `https://liiga.fi/api/v2/games?tournament=runkosarja&season=2027` (about 2.3 MB, so cache it)
- Standings: `https://liiga.fi/api/v2/standings/?season=2027`
- This is unofficial and undocumented: poll at most every few minutes. A free Liiga odds source was not found. The Odds API lists Liiga as paid: https://the-odds-api.com/sports/liiga-odds.html. This makes Liiga a natural fit for a team-rating model (Elo or Poisson on xG) priced against whatever retail posts.

## 7. NBB (Brazil)

- Official site: https://lnb.com.br. robots.txt [live-checked] has `Content-Signal: search=yes,ai-train=no,use=reference` and blocks ClaudeBot and other AI crawlers. **Lab stance:** limited reference use only. No bulk scraping by an AI agent without operator sign-off.
- `nbb-api` (PyPI, MIT) scrapes stats, standings and scores for NBB, LDB and Liga Ouro: https://pypi.org/project/nbb-api/0.1.5/
- ESPN NBB slug: empty (see §3). There is no Kalshi or Polymarket coverage.
- Conclusion: NBB is a "small model, small stakes, mostly pass" league.

## 8. Pinnacle (what is publicly known)

- The official API docs repo (https://github.com/pinnacleapi/pinnacleapi-documentation) says: "Access to Pinnacle API suite has been closed for the general public since July 23rd, 2025." Historical fair-use limits there: odds endpoints were "1 request per 2 minutes, per endpoint, per sportId", `/sports` at most once per 60 min, at most 2 IPs per client, and HTTP 429 "Notice of Excessive Request Activity".
- Guest/web API: a public R package (oddsR) calls `https://guest.api.arcadia.pinnacle.com/0.1/leagues/{leagueId}/matchups` (teams and ids) and `.../leagues/{leagueId}/markets/straight` (prices), joined on matchup id. It sends `X-API-Key`, `X-Session` and `Referer` headers. Source: https://rdrr.io/github/miken97/oddsR/src/R/pinnacle.R. League 1456 is labelled NHL in that code; other league ids are not verified here. **We did not use or record any key.** A DEV post describes the closure as killing the public API: https://dev.to/ryankr/pinnacle-killed-its-public-api-heres-how-to-get-pinnacle-odds-in-2026-with-code-39pe
- Risks: undocumented, may break or be blocked without notice, and the terms are unclear. Keep it behind the ingest adapter interface so that Kalshi/Polymarket, or a paid feed later, can substitute.

## 9. NBA stats / injuries (details in props-and-injury-latency.md)

- Official injury report PDFs: `https://ak-static.cms.nba.com/referee/injury/Injury-Report_YYYY-MM-DD_HH_MMAP.pdf` (15-min cadence since 2025-12-22). The index page is https://official.nba.com/nba-injury-report, which now redirects to https://www.nba.com/players/injury-report.
- `nba_api` (stats.nba.com wrapper): the README warns stats.nba.com "throttles rapid requests" and "does not respond to many cloud-hosting IP ranges". It suggests `time.sleep(1)` between calls, a 30 s default timeout, and optional `NBA_API_PROXY`. https://pypi.org/project/nba-api/. Running from the home Mac (residential IP) should work. A cloud runner probably will not.

## Sources
- https://docs.kalshi.com/llms.txt
- https://docs.kalshi.com/getting_started/quick_start_market_data
- https://docs.kalshi.com/getting_started/rate_limits
- https://docs.kalshi.com/api-reference/market/get-market-candlesticks
- https://docs.kalshi.com/getting_started/historical_data
- https://docs.polymarket.com/quickstart/introduction/rate-limits
- https://docs.polymarket.com/developers/CLOB/timeseries
- https://arxiv.org/abs/2605.00864
- https://www.football-data.co.uk/notes.txt
- https://www.football-data.co.uk/mmz4281/2526/E0.csv
- https://www.sportsbookreviewsonline.com/scoresoddsarchives/nba/nbaoddsarchives.htm
- https://www.kaggle.com/datasets/cviaxmiwnptr/nba-betting-data-october-2007-to-june-2024
- https://dss.princeton.edu/catalog/resource6741
- https://the-odds-api.com/historical-odds-data/
- https://the-odds-api.com/sports/liiga-odds.html
- https://liiga.fi/api/v2/schedule?tournament=runkosarja&season=2027
- https://lnb.com.br/robots.txt
- https://pypi.org/project/nbb-api/0.1.5/
- https://github.com/pinnacleapi/pinnacleapi-documentation
- https://rdrr.io/github/miken97/oddsR/src/R/pinnacle.R
- https://dev.to/ryankr/pinnacle-killed-its-public-api-heres-how-to-get-pinnacle-odds-in-2026-with-code-39pe
- https://pypi.org/project/nba-api/
- https://official.nba.com/nba-injury-report
- ESPN endpoints: https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard (and the others listed in §3)
