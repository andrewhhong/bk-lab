# X (Twitter) NBA injury news vs market repricing: prior evidence

Compiled 2026-12-02 for bk-lab. Question: does credible X news (beat writers, national insiders, official team accounts) land before the retail book reprices, and by how much?

Evidence labels: **[peer-reviewed]**, **[working paper]**, **[official]** (league, exchange or book documentation), **[journalism]**, **[vendor/affiliate]** (content from a seller of picks, data or sportsbook affiliation), **[anecdote]**, **[unverified]** (claim with no data behind it). We give a number only where the source page states it. Pages that would not load are listed as such.

## TL;DR

1. Academic work on liquid exchange markets (Betfair soccer) finds that big public binary news (goals) is priced within seconds, with no drift. Information that is *not* a reaction to a salient event, such as the aggregate tone of tweets, can stay unpriced for 60 s or longer. This is the closest analogue to "a beat writer tweets that X will not play".
2. We found **no peer-reviewed or data-backed study of NBA injury news vs sportsbook or prop repricing latency**. Every NBA timing figure we found ("within 60 seconds", "5-15 minutes", "2 hours") comes from affiliate or guide content that cites no data.
3. Book countermeasures are documented: retail house rules allow voiding bets at odds that "have not been updated ... after changed circumstances". Books suspend ("circle") markets on news. Since 2025-26 the NBA has restricted many prop types at partner books.
4. A backtest is feasible without retail history. Tweet IDs encode creation time to the millisecond. Kalshi gives free 1-minute candlesticks (bid/ask OHLC). Polymarket gives `prices-history` at 1-minute fidelity, which is coarser for resolved markets unless queried in chunks. retail latency itself can only be measured going forward, from operator-supplied snapshots.

## 1. How fast betting markets react to news

### 1a. Croxson & Reade (2014): goals in Betfair soccer [peer-reviewed]
- Croxson, K. & Reade, J.J. (2014), "Information and Efficiency: Goal Arrival in Soccer Betting", *Economic Journal* 124(575):62-91. Repository page https://centaur.reading.ac.uk/34884/ (it showed a bot wall when re-opened today; we quoted it in `docs/research/props-and-injury-latency.md` earlier).
- Finding as quoted in our earlier doc: after goals scored just before half-time, "prices update swiftly and fully", with no drift during the break. Brown et al. (below) summarise it as markets "found to accurately digest information on events (goals) almost immediately".
- Relevance: salient, public, unambiguous news in a liquid market leaves **no** speed edge. An NBA star ruled OUT by an official account is the NBA version of this.

### 1b. Brown, Rambaccussing, Reade & Rossi (2018): tweets vs Betfair [peer-reviewed]
- "Forecasting with Social Media: Evidence from Tweets on Soccer Matches", *Economic Inquiry* 56(3):1748-1763, DOI 10.1111/ecin.12506. Opened the accepted manuscript at https://ueaeprints.uea.ac.uk/id/eprint/64244/1/BetfairTwitterEI_revisedv2.pdf (repository record https://ueaeprints.uea.ac.uk/id/eprint/64244/).
- Data: 13.8 million tweets, about 5.2 per second, across 372 EPL matches in 2013/14, matched second by second to Betfair prices.
- Findings (quoted from the manuscript):
  - Overall positive tweet tone means a team is "3.39% more likely to win than contemporaneous betting prices imply". Right after goals and red cards the figure is "8.12%".
  - Speed: "stale Tweets still have information not in betting prices 60 seconds after the Tweet and later. Only when a Tweet follows a significant market event - such as a goal or a red card - is this social media information quickly digested by the market (approximately 10 seconds later)."
  - Betfair runs "a speed bump which creates a 5-9 second delay" on in-play orders.
  - Strategy after modelling the delay and execution time: "average returns of 2.28% from 903,821 bets", against -5.41% for all bets.
- Caveats: this measures in-play soccer on an exchange, using *crowd tone*, not a single sourced news post. The data is from 2013/14. Markets are faster now.
- Relevance: the pattern "salient event priced in about 10 s, non-salient information lingers" is the hypothesis to test for NBA. A beat writer's "X is going through warmups and looks limited" is non-salient. "X OUT" from the team account is salient.

### 1c. NBA-specific studies
- We searched SSRN, arXiv and Google for event studies of NBA injury news vs spread, total or prop moves and found **none**. One arXiv paper on COVID-era betting (https://arxiv.org/pdf/2109.07581) found NBA odds less efficient than other sports in that period, for unclear reasons. It does not cover injuries [working paper; only its abstract and summary seen].
- Affiliate sites claim an unnamed "study of nearly 49,000 NBA games" showing markets are slow to price star absences. We could not find authors or a link, so treat it as **[unverified]**.

### 1d. Finance analogues (labelled analogues, not sports)
- Chawla, Da, Xu & Ye (2016 WP), "Information Diffusion on Social Media: Does It Affect Trading, Return, and Liquidity?" https://academicweb.nd.edu/~zda/Retweet.pdf. Retweet diffusion produces "price pressure on the news day that is completely reverted the next day". Twitter "spreads stale news, albeit at a much higher speed than traditional media" [working paper]. Lesson: speed of spread is not the same as new information. A repost of news that is already out has no value.
- AP hacked-account hoax, 23 Apr 2013: the Dow fell 146 points "within seconds" of the false post (https://fortune.com/2013/04/24/should-bloomberg-be-afraid-of-twitter/) [journalism]. The same article reports Dataminr's claim that it alerted clients two minutes before major outlets [vendor claim]. Lesson: algorithmic traders react to credible-looking accounts within seconds, including false ones. Weight account credibility, and watch for hacked or parody accounts.
- Foucault, Hombert & Rosu, "News trading and speed" (NBER conference version https://conference.nber.org/conf_papers/f69879.pdf, seen only via a search snippet): machine-readable news coverage speeds price updates within the first 5 seconds [working paper, snippet only].

## 2. Practitioner evidence (NBA)

### 2a. How fast books move after insider news
- **Shams draft tweets, June 2023** [journalism]: after Charania's tweet, books saw "Bets started flooding in" and Scoot Henderson went from longshot to heavy favourite for No. 2 (Gouker, The Closing Line, 2023-06-27, https://closingline.substack.com/p/shams-the-nba-draft-and-us-sportsbooks). Search snippets for other coverage cite Henderson +175 to -700 and Brandon Miller -240 to +550. The pages carrying those figures (gamingtoday.com, reviewjournal.com) returned 403, so the numbers are **[snippet-only]**. This is a draft market, a thin information market, not a game line. It shows that an insider post moves a US book market by a large amount, but gives no seconds-level latency.
- **"Books suspend props within 60 s and reopen 5-15 min later; teammates adjust within 15-30 min"**: https://nbapropsbetting.com/articles/nba-injury-news-and-late-scratches/ (editorial team, 2026). **[vendor/affiliate, unverified]**: no data, no named books, no sample.
- **"Circling"** (taking a game off the board while repricing) and "gap measured in seconds, not minutes": Action Network education article https://www.actionnetwork.com/education/how-injuries-affect-betting-lines-a-guide-to-market-movement (403 when opened; claims from search snippets only) **[vendor/affiliate, snippet-only]**.
- Guides repeatedly claim that **secondary/teammate props and smaller books lag** the main line. This is plausible and matches the Brown et al. "non-salient information lingers" result, but every source we saw is affiliate content **[unverified]**.

### 2b. Reddit and community "injury snipe" / "news betting"
- reddit.com is blocked to our fetcher, and search engines returned no indexable r/sportsbook threads for these terms. See `docs/research/community-reddit.md` for earlier community notes. **We make no Reddit claims here.**
- The common forum view, as reflected in guides and in our earlier doc, is that news bettors get limited quickly at US books, and that "stale line" wins can be voided. This is **[anecdote]**; we found no measured account-limit data.

### 2c. Book countermeasures [official / journalism]
- **retail voidable "Error"**: house rules (MA, 2025-08-18; quoted in `docs/research/props-and-injury-latency.md`) cover odds "that have not been updated ... after changed circumstances related to the Event", and odds "meaningfully different" from similarly situated US books. **A pure latency snipe on retail carries void risk.**
- **Prop restrictions**: the NBA and partner books removed fouls, turnovers and missed-FT props, and props on two-way and 10-day players, in 2025-26 (Covers, 2025-10-31: https://www.covers.com/industry/sportsbooks-reportedly-working-with-nba-on-prop-markets-following-scandal-oct-31-2025). On 2026-10-16 they added restrictions on same-player multi-under parlays, unders for players under 12 min, opening tip and first basket, and some 3PT/REB/AST/STL/BLK props, plus an AI integrity monitor that ingests injury reports (SBR, 2026-10-20: https://www.sportsbookreview.com/news/nba-restricts-player-props-and-parlays-following-betting-scandals-oct-20-2026/). These restrictions **do not apply to Kalshi or Polymarket**.
- **Settlement inconsistency**: after in-game exits, retail, FanDuel, bet365 and Fanatics settle differently (Covers, 2026-10-30: https://www.covers.com/industry/watson-injury-highlights-sportsbooks-achilles-heel-oct-30-2026). Grade DNPs as void in any backtest, as our earlier doc already says.

### 2d. NBA injury-reporting rules [official]
- **Player Participation Policy** (NBA release 2023-09-13: https://nba.com/news/nba-board-of-governors-approves-new-player-participation-policy). A "star" is an All-NBA or All-Star selection in any of the prior 3 seasons. Teams may have no more than one star unavailable per game, and stars must be available for national TV and In-Season Tournament (now NBA Cup) games. Exceptions cover injuries, personal reasons and pre-approved back-to-backs. Fines of $100k and $250k are reported in press coverage but are not stated in the release. Effect for us: fewer surprise healthy-scratch rests of stars, so more late news is injury-driven.
- **Reporting deadlines** (official page, quoted in our earlier doc): 5 p.m. local the day before; game-day report 11 a.m.-1 p.m. local; "updated on a continual basis".
- **Cadence change Dec 2025**: NBC (2025-12-19: https://www.nbcsports.com/nba/news/nba-lays-out-injury-reporting-policies-reviewing-other-sports-betting-policies-tanking-rules) reports the league changed its injury-reporting rules by memo, noting teams "currently only have to update their injury report every hour". The PDF file names confirm the switch. `Injury-Report_2025-12-21_05PM.pdf` (hourly) and `Injury-Report_2025-12-22_05_15PM.pdf` (15-minute) both return HTTP 200 today at `https://ak-static.cms.nba.com/referee/injury/`. **Official reports therefore come at least every 15 minutes since 2025-12-22**, which caps the possible X lead on official-report news at roughly one 15-min interval plus PDF latency. Beat-writer reports of warmups, coach pregame quotes and "available but limited" fall outside that cap.

## 3. Can we backtest?

### 3a. X post timestamps
- X/Twitter post IDs are Snowflake IDs: 41 bits of "milliseconds since the chosen epoch", with the X epoch 1288834974657 ms (2010-11-04 01:42:54.657 UTC). Introduced in late 2010. Source: https://en.wikipedia.org/wiki/Snowflake_ID [reference]. Decode with `ts_ms = (id >> 22) + 1288834974657`. IDs are only roughly time-ordered across machines (clock skew of milliseconds), which is irrelevant at our resolution.
- So any post URL the operator captures (`x.com/<handle>/status/<id>`) gives a creation time to the millisecond with no API call. **The operator should always log the status ID**, not just the text.
- Caveat: deleted or edited posts. An edit creates a new ID, and the original ID still dates the first version.

### 3b. Exchange price history (a proxy for "market reaction" without retail history)
- **Kalshi** [official]: live `GET /series/{series}/markets/{ticker}/candlesticks` and archived `GET /historical/markets/{ticker}/candlesticks` (https://docs.kalshi.com/api-reference/historical/get-historical-market-candlesticks). `period_interval` is 1, 60 or 1440 minutes, with at most 5,000 periods per request. Returns yes_bid/yes_ask OHLC, trade-price OHLC, volume and open interest. The spec lists no security requirement, and the lab already uses Kalshi market data unauthenticated (see `docs/research/free-data-sources.md`). **Resolution is 1 minute**, so we can detect "moved within the minute" but cannot see seconds.
- **Polymarket** [official]: `GET https://clob.polymarket.com/prices-history?market=<token>&startTs&endTs&interval&fidelity` with no auth and `fidelity` in minutes (default 1) (https://docs.polymarket.com/api-reference/markets/get-prices-history.md). Returns `{t, p}` (one price, no bid/ask). A user report (https://github.com/Polymarket/py-clob-client/issues/216, Dec 2025) says resolved markets returned empty data below 12 h fidelity with `interval=max`. The workaround was explicit `startTs`/`endTs` in chunks of about 15 days at fidelity 60. 1-minute fidelity on resolved markets is untested by us **[anecdote]**.
- Implication: a retro study can measure, for each sourced X post at time `t_x`, the Kalshi or Polymarket game or prop price change in the minutes [t_x-5, t_x+15]. This tests "does news reach the *sharp* market before or after the post". It **cannot** measure retail lag. retail lag needs live operator-supplied retail snapshots going forward (hard rule 1: the lab never touches retail).

## 4. What is unknown (honest gaps)
- **No measured NBA latency number exists in what we found**: not for sides, totals or props, at retail or any book. All the seconds and minutes figures are affiliate claims.
- Whether retail prop repricing is automated off feeds (seconds) or partly manual (minutes), and whether it differs between star props and teammate props.
- How often credible X news *precedes* the next official 15-min PDF, and by how much. This is likely largest for warmup and pregame-presser news within 60 min of tip.
- Whether minute-level Kalshi candles are dense enough on NBA props (thin volume means null trade prices, so use bid/ask).
- Polymarket 1-min history availability for resolved sports markets.
- retail's void and limit practice on news-timed bets in recreational accounts. It is documented as *possible* in the house rules, but the frequency is unknown.
- Selection bias. Posts the operator reads at about 30/min are not all posts. Log read time (`t_seen`) separately from post time (`t_x` from the ID). The operator's own lag is part of the real-world edge.

## 5. Suggested measurement (for the lab, not a result)
For each sourced post, record `t_x` (from the Snowflake ID), `t_seen` (operator ingest), `t_pdf` (first official report listing the same status), the Kalshi/Polymarket mid at t_x-1m, +1m, +5m and +15m, and, when the operator supplies them, retail snapshots. Report the median and IQR of `t_reprice - t_x` and the share of posts with `t_x < t_pdf`, with n and a CI. Claim no edge until n >= 100 news events, and grade DNPs as void.
