# X injury/lineup news signal: does credible X news land before retail reprices?

Status: **testing**. Historical backtest run 2026-12-02 on 126 posts (results below); forward retail study not started.
**No live alerting.**
Evidence labels as in our other docs; full sourced evidence is in [x-news-evidence.md](x-news-evidence.md).

## TL;DR
- **Question.** How often does credible X news (official team accounts, primary beat writers, established national
  insiders; no rumor or tout accounts) come out *before* retail reprices the affected markets? By how many minutes, and how
  many cents does the price then move?
- **Prior evidence.**
  - No data-backed NBA latency study exists. Every "within 60 seconds" or "5–15 minutes" figure we found is
    affiliate content with no data.
  - The closest real evidence is from soccer on Betfair (Brown et al. 2018, *Economic Inquiry*). Salient news (goals,
    red cards) was priced about 10 s after related tweets. Non-salient tweet information stayed unpriced 60 s or
    longer, and a tweet-tone strategy returned +2.28% over 903,821 bets.
  - Croxson & Reade (2014) found goals are priced "swiftly and fully".
  - **Expectation:** a star ruled OUT by an official account is the salient case, probably priced fast, with little
    edge. If any edge exists, it's more likely in **softer news** (warmups, "limited", coach pregame quotes, late
    lineup changes) and in **teammate props**.
- **Account risk.** retail can void bets at odds "not updated … after changed circumstances". News-timed bets carry both
  void and limit risk, so this stays a measurement study until the numbers justify anything else.
- **What we can backtest now vs. forward only:**

| measurement | backtestable now? | how |
|---|---|---|
| X post time vs official NBA injury report time | **yes** | Post IDs encode creation time to the ms. Official 15-min PDFs are archived back to 2022 (hourly before 2025-12-22) |
| X post time vs **sharp/exchange** reaction (Kalshi, Polymarket) | **yes, with limits** | Kalshi 1-min candlesticks (bid/ask) and Polymarket `prices-history` (1-min, chunked for resolved markets). Thin props may have no trades |
| X post time vs **Pinnacle** reaction | forward only | our Pinnacle snapshots start 2026-12-02 (10-min cadence; 4–5 min near tip via the close job) |
| X post time vs **retail** reaction | **forward only** | no retail price history exists to us. retail prices come only from ESPN (main lines) and the operator's retail drops; the lab never touches retail |
| operator read lag (post time → operator saw it) | forward | optional `seen_at` field in each JSONL line |

## Design (what's built)
`src/bk_lab/models/x_signal.py`; CLI `bk x-ingest`, `bk x-report`, `bk x-plan`. It runs inside the 15-min injury job
as data collection only.

1. **Ingest.** The operator drops JSONL in `data/x_inbox/` (`id, author, created_at, text, url`, optional `seen_at`).
   - Post time = **snowflake time from the id** (`(id >> 22) + 1288834974657` ms). `created_at` is kept and a
     mismatch over 2 min is flagged.
   - Posts are deduplicated by id. Only handles in `config/x_sources.toml` are credible; others are stored but
     excluded.
2. **Parse.** Players are matched against this season's roster (ESPN box scores plus official injury reports).
   - Full names always match. A bare last name matches only for team accounts and beat writers, and only if it's
     unique on that team.
   - Status comes from the sentence that names the player: out / doubtful / questionable / available (incl.
     probable, upgraded) / starting.
3. **Link to the official report.** The nearest official status change for that player (±12/24 h, preferring a
   consistent status) gives `lead_vs_official_min` (positive = X first).
   - If the last report before the post already said the same thing, the mention is marked **already known** and
     excluded: reposting known news has no value (cf. Chawla et al., stale news on Twitter).
4. **Price moves.** For each fresh mention, the affected markets are:
   - the player's props
   - the top teammates' props (via the M5 redistribution model)
   - the game ML / spread / total

   For each of those, at **retail** (ESPN + operator drops), **Pinnacle**, **Kalshi** and **Polymarket**, the matcher takes the
   price just before the post and the first line or price move (≥2 cents) after it:
   - `lead_min_lo` … `lead_min_hi`: the move happened after the last unchanged snapshot and by the first changed
     one. We never claim a precision we don't have.
   - `cents`: American-odds distance (−110 → −130 = 20), plus `line_delta`.
   - `resolution_min`: the median sampling gap for that series.
5. **Headline numbers** (`bk x-report`):
   - median lead vs official and the share of posts where X came first
   - the operator's read lag
   - per book: markets tracked and moved, median lead bracket and cents, and the share still unmoved 5 min after the
     post

## Honest limits
- **Sampling resolution.** retail prices arrive only when the operator drops them or ESPN updates (main lines). Pinnacle and
  exchanges are sampled every 10 min, or ~4–5 min near tip. Leads under our sampling gap are reported as brackets,
  not points. Detecting a "beat retail by 2 minutes" edge needs retail drops every 1–2 min around news, which is the operator's call.
- **The operator's read lag is part of the real edge.** A post that retail reprices 3 min later is worthless if we read it at 4.
  Log `seen_at`.
- **Selection bias.** The operator reads about 1,000 posts/day out of everything posted. The study measures *our* feed,
  which is what matters for us, but it's not a census.
- **Parsing.** Regex status parsing misses sarcasm, conditionals ("expected to play if…"), and multi-player posts
  with mixed statuses. Mentions keep the sentence, so a sample can be audited by hand. Expect some false matches
  until audited.
- **Attribution.** A move after a post isn't proof the post *caused* it: the same news may reach books through
  feeds. Comparing against Pinnacle and exchange timing shows whether retail lags the sharp market, which is what an
  edge would actually require.
- **Sample size.** No edge claim before n ≥ 100 fresh news events with retail prices on both sides of the post, and
  CLV of any resulting paper trades graded as void for DNPs.
- **Handles.** All 66 were confirmed by the operator on X on 2026-12-02. Beat writers change jobs mid-season, so re-check
  monthly.
- **Index lag.** X search lags about 1–2 min, so actionable lead = market reaction time − post time − index lag − operator
  read lag. `seen_at` captures the last two together.

## Prior evidence (summary; details and URLs in [x-news-evidence.md](x-news-evidence.md))
- Brown, Rambaccussing, Reade & Rossi (2018), *Economic Inquiry* 56(3), Betfair soccer, 13.8M tweets: salient events
  absorbed in about 10 s; other tweet information lingers 60 s or more; +2.28% over 903,821 bets vs −5.41% baseline.
  **[peer-reviewed]**. https://ueaeprints.uea.ac.uk/id/eprint/64244/
- Croxson & Reade (2014), *Economic Journal*: goals priced "swiftly and fully" with no drift. **[peer-reviewed]**.
  https://centaur.reading.ac.uk/34884/
- NBA-specific: **no study found**. Affiliate claims of "props suspended within 60 s, reopened 5–15 min" are
  **[unverified]**. https://nbapropsbetting.com/articles/nba-injury-news-and-late-scratches/
- Insider posts *do* move US book markets hard (Shams, 2023 draft: Henderson repriced from longshot to heavy
  favourite) **[journalism]**, but no seconds-level timing exists.
  https://closingline.substack.com/p/shams-the-nba-draft-and-us-sportsbooks
- Countermeasures: retail can void stale-odds bets; the NBA restricted many prop types at partner books in 2025-26 and on
  2026-10-16 (not at Kalshi or Polymarket); official reports every 15 min since 2025-12-22, which caps the possible X
  lead on report-type news at about one interval. https://www.sportsbookreview.com/news/nba-restricts-player-props-and-parlays-following-betting-scandals-oct-20-2026/
- Reddit: blocked for our fetchers. **No Reddit claims are made.**

## Sources and read budget
`config/x_sources.toml`. Ranked. **All 66 handles were checked by the operator on X (public lookups, 2026-12-02)**, which
fixed four entries:
- **@UnderdogNBA:** @Underdog__NBA doesn't exist. Kept disabled as a DFS-owned relay.
- **UTA:** @NBASarah moved to the Star Tribune; replaced by @shre98 (Salt Lake Tribune).
- **NOP:** @RodWalkerNOLA is a columnist, not the beat; replaced by @Jim_Eichenhofer (Pelicans.com, medium).
- **MIL:** Owczarski stays the named writer, but his X account is abandoned, so it isn't polled. @fmaddenNBA was
  added as a secondary source.

Also raised to high: CLE, LAC, POR, PHX official, @TheSteinLine, @ChrisBHaynes. CHA @rodboone stays medium.

| rank | handle | name | confidence | confirmed on X | enabled |
|---|---|---|---|---|---|
| 1 | @ShamsCharania | Shams Charania | high | yes | yes |
| 2 | @UnderdogNBA | Underdog NBA (Underdog Fantasy news desk) | medium | yes | **no** (DFS-operator relay; benchmark only) |
| 3 | @WindhorstESPN | Brian Windhorst | high | yes | yes |
| 4 | @JakeLFischer | Jake Fischer | high | yes | yes |
| 5 | @TheSteinLine | Marc Stein | high | yes | yes |
| 6 | @ChrisBHaynes | Chris Haynes | high | yes | yes |

| team | official | primary beat writer | secondary |
|---|---|---|---|
| ATL | @ATLHawks (high) | @WilliamsLaurenL: Lauren L. Williams, Atlanta Journal-Constitution (high) |  |
| BKN | @BrooklynNets (high) | @NYPost_Lewis: Brian Lewis, New York Post (high) |  |
| BOS | @celtics (high) | @ByJayKing: Jay King, The Athletic (high) |  |
| CHA | @hornets (high) | @rodboone: Rod (Roderick) Boone, Freelance / Sporting News (formerly Charlotte Observer) (medium) |  |
| CHI | @chicagobulls (high) | @KCJHoop: K.C. Johnson, Chicago Sports Network (CHSN) (high) |  |
| CLE | @cavs (high) | @ChrisFedor: Chris Fedor, cleveland.com (high) |  |
| DAL | @dallasmavs (high) | @christianpclark: Christian Clark, The Athletic (high) |  |
| DEN | @nuggets (high) | @BennettDurando: Bennett Durando, The Denver Post (high) |  |
| DET | @DetroitPistons (high) | @omarisankofa: Omari Sankofa II, Detroit Free Press (high) |  |
| GSW | @warriors (high) | @anthonyVslater: Anthony Slater, ESPN (high) |  |
| HOU | @HoustonRockets (high) | @WillGuillory: Will Guillory, The Athletic (high) |  |
| IND | @Pacers (high) | @ScottAgness: Scott Agness, Fieldhouse Files (high) |  |
| LAC | @LAClippers (high) | @LawMurrayTheNU: Law Murray, The Athletic (high) |  |
| LAL | @Lakers (high) | @DanWoikeSports: Dan Woike, The Athletic (high) |  |
| MEM | @memgrizz (high) | @DamichaelC: Damichael Cole, The Commercial Appeal (high) |  |
| MIA | @MiamiHEAT (high) | @eric_nehm: Eric Nehm, The Athletic (high) |  |
| MIL | @Bucks (high) | @JimOwczarski: Jim Owczarski, Milwaukee Journal Sentinel (high) — *X inactive; not polled* | @fmaddenNBA: Frank Madden, Brew Hoop / Locked On Bucks (medium) |
| MIN | @Timberwolves (high) | @JonKrawczynski: Jon Krawczynski, The Athletic (high) |  |
| NOP | @PelicansNBA (high) | @Jim_Eichenhofer: Jim Eichenhofer, Pelicans.com (medium) |  |
| NYK | @nyknicks (high) | @FredKatz: Fred Katz, The Athletic (high) |  |
| OKC | @okcthunder (high) | @Justintohoops: Justin Martinez, The Oklahoman (high) |  |
| ORL | @OrlandoMagic (high) | @therealBeede: Jason Beede, Orlando Sentinel (high) |  |
| PHI | @sixers (high) | @PompeyOnSixers: Keith Pompey, The Philadelphia Inquirer (high) |  |
| PHX | @Suns (high) | @DuaneRankin: Duane Rankin, The Arizona Republic (azcentral) (high) |  |
| POR | @trailblazers (high) | @jwquick: Jason Quick, The Athletic (high) |  |
| SAC | @SacramentoKings (high) | @James_HamNBA: James Ham, The Kings Beat (high) |  |
| SAS | @spurs (high) | @JMcDonald_SAEN: Jeff McDonald, San Antonio Express-News (high) |  |
| TOR | @Raptors (high) | @BlakeMurphyODC: Blake Murphy, Sportsnet (high) |  |
| UTA | @utahjazz (high) | @shre98: Shreyas Laddha, The Salt Lake Tribune (high) |  |
| WAS | @WashWizards (high) | @JoshuaBRobbins: Josh Robbins, The Athletic (high) |  |

**Read budget.** The operator's tests on 2026-12-02 found:
- One read = one search query.
- OR'd `from:` terms work, including the full list in a single query (documented limit 1,024 characters, practical
  ceiling at least 1,357; we pack to ≤1,000).
- Results paginate at 25 posts.
- **Index lag is about 1–2 min**, which adds to any actionable lead. The post *time* still comes from the post ID.
- Full-archive search (`search_posts_all`) works back to 2009, so the historical backtest isn't limited to 7 days.
- Live queries use `from:` only, with no keyword clause. A bare "out" is noisy and simple out/injury clauses miss
  words like "sidelined", so status parsing happens on our side.

Plan per game day (`bk x-plan --games N`; exact queries with `--teams DEN,PHI,...`):

| component | rule | 10 games | 15 games |
|---|---|---|---|
| national query (5 insiders, 1 query) | every 2 min 16:00–23:30 ET, every 10 min 10:00–16:00 | 261 | 261 |
| playing-team query (beat + official + secondary, ≤1,000 chars each) | every 3 min from 2 h before the first tip to 15 min after the last, + 11:00–14:00 sweep every 15 min | 127 (1 query) | 254 (2 queries) |
| overflow re-reads (full pages of 25) | 10% | 39 | 52 |
| **live total** | | **427 / 1,000** | **567 / 1,000** |
| left for historical backfill | | 573 | 433 |

Peak load is about 1.17 reads/min against the 30/min limit.

## Historical backtest (built 2026-12-02)
- `src/bk_lab/ingest/kalshi_history.py`: settled NBA markets plus 1-minute bid/ask candlesticks from Kalshi's
  public API. Cached on disk; live endpoint with historical fallback. Verified back to the season opener.
- `src/bk_lab/backtest/x_backtest.py`, CLI `bk x-candidates` / `bk x-backtest`:
  1. **Candidates:** 156 news events this season (125 absence-streak starts, 31 returns) for regulars, from box
     scores.
  2. **Ranking:** by the pre-game Kalshi game-market move. The 20 biggest games, with one full-archive query per
     team, are in [x-backfill-requests.md](x-backfill-requests.md). Top: CLE 11-14 (Mitchell + Harden out,
     0.58 → 0.24), PHI 11-18 (Maxey + Brown out, 0.59 → 0.35), NYK 11-21 (Towns + Anunoby out, 0.67 → 0.47),
     LAL 11-08 (Dončić out, 0.47 → 0.29).
  3. **Backfill:** the operator drops historical posts in `data/x_inbox/backfill/`. Per credible mention, the backtest
     measures:
     - lead vs the **archived official PDFs** (15-min reports; hourly before 2025-12-22)
     - the **Kalshi 1-minute reaction** on the team's game market and the points ladder closest to 50% for the
       player and top teammates. Lead is bracketed to the minute; the move is in probability cents.
- This measures the sharp/exchange market's reaction, **not retail's**. retail lag stays a forward paper study.

## Backtest results (2026-12-02): 126 historical posts, 20 games

**Data.**
- **Posts:** the operator's full-archive search, Oct 23 – Dec 1: 26 query files, 126 posts, all from credible handles. File
  16-TOR is empty, a genuine miss: Blake Murphy posted nothing in the window, and @Raptors posts never named Barnes or
  Quickley. 8 long posts were hydrated to full text.
- **Mentions:** the parser found 120 player mentions (66 posts named no player with a status, e.g. replies and game
  chatter). Taking the **earliest post per player and status per game** gives **81 distinct news events**. That is
  the unit used below, since later posts repeating the same news can't carry an edge.
- **Official comparison:** about 1,000 archived official PDFs, polite and cached (15-min reports from 4 h before to
  4 h after each post, hourly for the look-back and to +14 h).
- **Kalshi:** 1-minute bid/ask candles. Each market was fetched once for the game-day window.

**1. X vs the official injury report** (71 events with an official counterpart; 5 "starting" and 5 unmatched excluded)
- **X was first in 13 of 71 (18%).** Median lead −8.8 min, interquartile range −1,240 to −1.4 min.
- **58 events (82%) repeated news already on the report.** For those, the report had it a median of 52 min before
  the post. Most credible X injury posts restate the official report.
- **The 13 fresh events came from 9 posts in 7 games** (Dončić ×2, Wembanyama, Fox, Reaves, Haliburton ×2, Avdija,
  Nembhard, Nesmith, Toppin, Jalen Johnson, Adem Bona).
  - **Leads:** 4.8–14.1 min for 8 events (the typical "beat the next 15-min PDF" case). 263.8 min for Shams on
    Haliburton's hamstring (Oct 28).
  - **About 7 h for 4 day-before "questionable" posts** (Dončić Nov 7, Jalen Johnson, Adem Bona). Teams announce at
    about 5 p.m. ET but their entry appears in the league PDF hours later. Treat these as partly a PDF-publication
    artifact, not information the market lacked.

**2. Kalshi reaction after fresh posts.** Fresh news moves the sharp market, and fast.
- **Game market:** moved ≥2¢ in **12 of 13** fresh events, median **2.5 min** after the post (10 of 13 within 5 min),
  median first move **3.5¢**.
- **Teammate points ladders:** 10 of 11 moved, median **1.7 min**, 3.25¢.
- **The player's own ladder:** 5 of 6 moved, median 8.8 min, 2¢. Ladders on the absent player are often thin or
  pulled.
- **Placebo:** the same markets, on the same day, at times 2–4 h before each post with no post. Shares of rows with a
  ≥2¢ move within N minutes (rows count each market per mention, so multi-player posts repeat a market):

| # | date | team(s) | posts | news events | with official | median lead vs official (min) | X first | already known |
|---|---|---|---|---|---|---|---|---|
| 01 | | | 1 | 0 | – | – | – | – |
| 02 | 2026-11-18 | ORL/PHI | 4 | 11 | 11 | -1239 | 0 of 11 | 11 |
| 03 | 2026-11-21 | NYK/POR | 2 | 3 | 3 | -10 | 1 of 3 | 2 |
| 04 | 2026-11-08 | LAL | 6 | 2 | 2 | 212 | 2 of 2 | 0 |
| 05 | 2026-11-23 | SAS | 6 | 3 | 3 | 14 | 2 of 3 | 1 |
| 06 | 2026-10-24 | GSW | 6 | 3 | 0 | – | – | 0 |
| 07 | 2026-11-09 | LAL | 7 | 4 | 4 | -2 | 1 of 4 | 3 |
| 08 | 2026-10-28 | LAL | 5 | 1 | 0 | – | – | 0 |
| 09 | 2026-11-02 | ATL/IND | 12 | 2 | 2 | 206 | 1 of 2 | 1 |
| 10 | 2026-11-11 | OKC | 12 | 1 | 0 | – | – | 0 |
| 11 | 2026-10-28 | IND | 9 | 10 | 10 | -14 | 5 of 10 | 5 |
| 12 | 2026-11-22 | MIA/OKC | 9 | 12 | 12 | -1460 | 0 of 12 | 12 |
| 13 | 2026-11-30 | DEN/DET | 10 | 15 | 14 | -9 | 0 of 14 | 14 |
| 14 | 2026-10-30 | PHI | 4 | 2 | 2 | -896 | 0 of 2 | 2 |
| 15 | 2026-11-28 | CHI | 4 | 3 | 2 | -2 | 0 of 2 | 2 |
| 17 | 2026-11-24 | DET | 1 | 1 | 1 | -2 | 0 of 1 | 1 |
| 18 | 2026-11-23 | PHI | 6 | 3 | 3 | -3 | 1 of 3 | 2 |
| 19 | 2026-11-13 | CLE/MIA | 3 | 4 | 2 | -124 | 0 of 2 | 2 |
| 20 | 2026-11-30 | SAS | 19 | 1 | 0 | – | – | 0 |
| 16 | 2026-11-06 | TOR | 0 | 0 | – | – | – | – |

| # | game market: moved / n, median min, median ¢ | player ladder | teammate ladders |
|---|---|---|---|
| 02 | 7/11, 52m, 2.0¢ | 1/3, 22m, 2.5¢ | 2/8, 11m, 2.2¢ |
| 03 | 3/3, 67m, 2.0¢ | 3/3, 55m, 2.5¢ | 4/5, 15m, 2.5¢ |
| 04 | 2/2, 2m, 4.2¢ | 1/1, 9m, 2.0¢ | 1/1, 1m, 2.5¢ |
| 05 | 2/3, 0m, 4.0¢ | 1/2, 1m, 5.0¢ | 5/6, 1m, 4.0¢ |
| 06 | 0/3, –m, –¢ | – | – |
| 07 | 4/4, 90m, 3.0¢ | 2/2, 55m, 2.0¢ | 6/6, 53m, 2.5¢ |
| 08 | 1/1, 19m, 2.0¢ | – | 2/2, 2m, 7.5¢ |
| 09 | 0/2, –m, –¢ | – | – |
| 10 | 1/1, 5m, 3.0¢ | 0/1, –m, –¢ | 2/2, 0m, 4.5¢ |
| 11 | 5/10, 3m, 3.5¢ | 2/2, 20m, 3.2¢ | 2/4, 2m, 5.8¢ |
| 12 | 4/12, 8m, 4.0¢ | 3/4, 19m, 6.0¢ | 18/23, 6m, 3.5¢ |
| 13 | 0/15, –m, –¢ | 7/8, 8m, 3.5¢ | 7/11, 5m, 2.5¢ |
| 14 | 0/2, –m, –¢ | – | – |
| 15 | 2/3, 47m, 2.2¢ | 1/3, 0m, 2.5¢ | 1/2, 2m, 3.0¢ |
| 17 | 1/1, 1m, 2.5¢ | 0/1, –m, –¢ | 2/2, 13m, 6.8¢ |
| 18 | 2/3, 77m, 2.0¢ | 2/2, 70m, 2.0¢ | 2/2, 33m, 2.2¢ |
| 19 | 0/4, –m, –¢ | 2/3, 35m, 2.2¢ | 2/3, 98m, 2.5¢ |
| 20 | 0/1, –m, –¢ | – | – |

| market | horizon | fresh posts (X first) | posts repeating known news | placebo (no post) |
|---|---|---|---|---|
| game | 5 min | 56% | 2% | 0.3% |
| game | 15 min | 56% | 6% | 1.7% |
| game | 60 min | 56% | 26% | 17.2% |
| player | 5 min | 22% | 9% | 2.1% |
| player | 15 min | 78% | 30% | 6.9% |
| player | 60 min | 89% | 70% | 26.2% |
| teammate | 5 min | 48% | 13% | 2.3% |
| teammate | 15 min | 52% | 27% | 4.3% |
| teammate | 60 min | 71% | 48% | 15.7% |

(n rows: game 120 after posts / 290 placebo; player 49 / 145; teammate 126 / 350.)


**What this means**
1. **When credible X news is genuinely new, the sharp exchange reprices within about 1–3 minutes.** For fresh posts
   that's 56% of game-market rows within 5 min, vs 0.3% placebo. Posts that repeat known news barely move it
   (2.5%), as expected.
2. **For a retail edge, the whole chain must finish before retail reprices:** X's 1–2 min index lag, the operator's read lag, and
   the time to act. Kalshi has typically moved within 1–3 minutes. So any retail edge requires retail to be materially slower
   than the exchange. That's plausible for props (the research says teammate props lag), but **unmeasured**.
3. **Only ~18% of credible X injury posts carry news the official report doesn't already have.** The useful signal
   is rare: about 13 events across 20 high-impact games over 6 weeks.

**Verdict: still testing.**
- **Against "keep":** the sample is small (13 fresh events, 7 games), the market reacts in minutes, and retail lag is
  unknown.
- **Against "cut":** the information is real (the placebo is clean), and teammate props may lag at retail.

The deciding measurement is forward: retail prices around fresh posts. That needs the live X drops with `seen_at` plus
frequent retail prop drops.

**Caveats**
- **Small n:** 13 fresh events / 7 games. All shares above carry wide uncertainty.
- **Parser limits:** status parsing is rule-based. It was audited on this drop and fixed for multi-player posts (no
  more whole-post fallback). 2 known misreads remain (e.g. "have now ruled out SGA" read as questionable, because
  the text after the name said questionable earlier).
- **5 events had no official match**, mostly rest/back-to-back outs (Dončić Oct 28, Curry Oct 24), which can be
  listed late or under a different status.
- **The biggest market move had no credible coverage:** CLE Nov 14 (Mitchell + Harden out, 0.58 → 0.24) produced only
  one post and no status mention from our handles. Our handle set doesn't cover every breaking source.
- **Selection:** games were picked for big pre-game moves, so this is the high-impact tail, not average nights.
- **Resolution:** official reports are 15-min, so leads are measured to the next report (≤15 min error). Kalshi is
  1-min, so its leads are bracketed [n−1, n]. Rows over-count multi-player posts; the distinct-event numbers above
  correct for that.

## Next steps
1. Forward study: live X drops (with `seen_at`) plus retail prop drops every few minutes around injury windows. Measure
   retail lead after fresh posts vs Kalshi's. Decide keep/cut after ~30 fresh events with retail prices on both sides.
2. If retail lag looks real, test paper trades on teammate props (CLV-graded) before any alerting. Alerting still needs
   an explicit go-ahead (retail void/limit rules).
