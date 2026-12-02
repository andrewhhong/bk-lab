# Player props and injury-news latency

Researched 2026-12-02. Evidence labels: **[official]** = league or book primary document; **[data]** = a quantitative study with a stated sample; **[vendor data]** = quantitative but published by someone selling tools; **[anecdote/SEO]** = unsourced blog claims; **[live-checked]** = we hit the URL ourselves on 2026-12-02.

## TL;DR for the lab

1. **NBA injury report URL pattern [live-checked]:**
   `https://ak-static.cms.nba.com/referee/injury/Injury-Report_{YYYY-MM-DD}_{hh}_{mm}{AM|operator}.pdf`, for example `Injury-Report_2026-12-02_11_15AM.pdf`. Reports come **every 15 minutes, labelled in ET**. The file name format changed on **2025-12-22**: before that it was hourly `Injury-Report_{YYYY-MM-DD}_{hh}{AM|operator}.pdf` (e.g. `_05PM.pdf`), and the old names exist back to at least 2022. We found the cutover date by probing. Index page: https://official.nba.com/nba-injury-report (redirects to nba.com/players/injury-report). Poll the next expected file name rather than scraping the page. Keep polite intervals: one HEAD every 1-2 minutes around the :00/:15/:30/:45 marks.
2. **Reporting deadlines [official]:** teams must list status by **5 p.m. local the day before** a game. For the second game of a back-to-back the deadline is **1 p.m. local on game day**. A game-day report is due between **11 a.m. and 1 p.m. local** (8-10 a.m. for tip-offs at 5 p.m. or earlier), "updated on a continual basis" after that. The highest-value news windows are therefore the day-before 5 p.m. local report, the late-morning game-day report, and the final roughly 90 minutes before tip, when statuses change from questionable.
3. **retail will void "stale" bets [official]:** the retail book house rules (MA, 2025-08-18) define a voidable "Error" to include bets at odds "meaningfully different ... from the odds offered in the United States for the same bet by sportsbooks similarly situated" and bets at odds "that have not been updated ... after changed circumstances related to the Event". Promotions are carved out of the odds-difference clause. **Implication: a pure injury-latency snipe on retail carries void risk as well as limit risk.** Prefer edges where our number differs from the market for model reasons (minutes redistribution on teammates) over grabbing a line retail simply has not moved yet.
4. **Where the lag likely lives:** books tend to pull the injured player's own props quickly. Practitioner writing (unverified, [anecdote/SEO]) consistently says **teammates' props** (the usage and minutes beneficiaries) reprice more slowly. Estimates range from minutes to an hour, and no rigorous study exists. **The lab should measure this itself** (M5: log retail prop prices from the operator feed against injury-report timestamps).
5. **Over tax [vendor data]:** across 215,532 retail props, overs hit about **1.4 points** below the no-vig price (1.7 points in the NBA; NBA threes 2.5). Only about **33%** of retail-overs CLV was "real" versus about **95%** for unders. Apply an under-lean correction to retail prop fair lines, and do not count over CLV at face value. Source: upside.tools (sells tools; one-author analysis).
6. **Backtest trap [data, unreviewed]:** the sports-quant repo found an NBA prop "signal" that passed a pre-registered test only because inactive players were graded as losses. Kalshi settles inactive players at a fair price, and retail voids them. Scored correctly, the player model added nothing (weight 0.02, SE 0.05), and every prop rule lost money. **Grade DNPs as void or push in every backtest.**
7. **Minutes/usage model:** use nba_api `PlayerGameLogs` / `LeagueGameLog` to build "with vs without player X" splits (WOWY), and `TeamPlayerOnOffDetails` for on/off rates. `BoxScoreUsageV3` and `BoxScoreAdvancedV3` give per-game usage, and `GameRotation` gives stint-level minutes. Start simple: redistribute the absent player's minutes pro rata by position among the next players in the rotation, and redistribute usage in proportion to current usage. Shrink toward the team's season-average role. Calibrate on past absences before trusting any number.

---

## 1. NBA injury report: rules, timing, format

### Rules [official]
Verbatim from the current page (titled "NBA Injury Report: 2026-27 Season"), fetched via https://official.nba.com/nba-injury-report:
> "By 5 p.m. local time the day before a game (other than the second day of a back-to-back), teams must designate a participation status and identify a specific injury, illness, other medical condition, or other reason for any player whose participation in the game may be affected for any reason. For the second game of a back-to-back, teams must report the above information by 1 p.m. local time on the day of the game. In addition, teams are required to submit a game-day injury report between 11 a.m. and 1 p.m. local time (and between 8 and 10 a.m. for tip-offs 5 p.m. or earlier) on game days (besides the second game of a back-to-back). Reports are updated on a continual basis throughout the day."

Deadlines are in **team-local** time and file names are in **ET**. Convert using the arena timezone.

### URL pattern [live-checked]
- The index page listed 46 PDFs for 2026-12-02 at 15-min spacing (12:00 AM ... 11:15 AM ET so far).
- Current pattern: `https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-02_11_15AM.pdf` returned HTTP 200, about 94 KB.
- Probe results (HTTP status):
  - `_2025-12-21_05PM` 200, `_2025-12-21_05_00PM` 403
  - `_2025-12-22_05_00PM` 200, `_2025-12-22_05PM` 403
  - `_2024-01-15_05PM`, `_2022-01-15_05PM` 200 (old hourly style)
  - `_2026-01-10_05_15PM`, `_2026-03-10_05_15PM` 200 (15-min style)
- A missing file returns **403** (S3), not 404. Treat 403 as "not published (yet)".
- Historical PDFs back to at least 2022 are fetchable. That gives a free point-in-time injury history for backtests, provided the PDFs get parsed.

### PDF contents [live-checked]
`pdftotext -layout` gives columns: `Game Date | Game Time | Matchup | Team | Player Name | Current Status | Reason`. Statuses seen: Out, Questionable (the league also uses Probable, Doubtful and Available). Reasons are prefixed `Injury/Illness - ...` or `G League - Two-Way` / `On Assignment`. Teams that have not filed show `NOT YET SUBMITTED`, which is a useful signal of an imminent update. The layout wraps long reasons across lines and repeats team and matchup only once per block, so the parser must forward-fill. (`pdfplumber` or `camelot` table extraction would be more robust than plain text.)

### Secondary JSON
ESPN `https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries` [live-checked] gives JSON with long comments (beat-writer style). This is good for reasons and context. Its timing relative to the PDF is unknown, so measure it.

## 2. How fast do books reprice after injury news?

- **No peer-reviewed study of NBA prop repricing after injury news was found.** Searches returned only betting blogs.
- Blog claims, all **[anecdote/SEO]** with no data shown, quoted so the lab can test them. These come from web-search result snippets; we did not open the pages:
  - Books "suspend the prop markets for the affected player and his closest replacement within 60 seconds", then reopen 5-15 min later: https://nbapropsbetting.com/articles/nba-injury-news-and-late-scratches/
  - Teammate "ripple effects on player props lag by 15-45 minutes, sometimes longer": https://bettingnbaplayers.com/articles/nba-injury-impact-betting/ (the same theme appears on https://nbabettingsystem.com/articles/nba-injury-impact-on-betting-lines/)
  - "approximately 80% of the full impact within the first hour": https://www.bettingonline.org/sports/basketball/nba-injuries/
- Adjacent academic evidence, for **main markets on exchanges, not props**: Croxson & Reade (2014, Economic Journal 124(575):62-91) studied goals scored just before half-time and found "prices update swiftly and fully", with no post-goal drift. https://centaur.reading.ac.uk/34884/ This means big, public, binary news in liquid markets gets priced fast. Any latency edge will be in **thin, derived markets** (teammate props, alt lines) and in **inference** (how minutes redistribute), not in speed alone.
- Market-movement evidence: Simon (2024, Management Science) found MLB lines **overreact**, with negatively autocorrelated moves across 3,681 games and 4 books. Early moves partly reverse. https://doi.org/10.1287/mnsc.2022.00456
- 2026 context **[anecdote with an unpublished sample]**: bettingonline.org claims max-bet limits on player props fell 20-35% versus Q4 2025 at retail, FD, BetMGM and Caesars (internal sample of 200+ markets). It also says flagged accounts can drop to $50 or $20 per prop. https://www.bettingonline.org/news/player-prop-limits-2026.html. At $5-10 units this is unlikely to bind before a soft limit does.

**What the lab should do (M5):** record `t_report` (PDF first seen), `t_espn` (ESPN JSON change), and each retail price snapshot for the absent player and the top 3 teammates. Use only operator-provided retail prices, never touching retail. Then report the median and IQR of `t_reprice - t_report` and the size of the move. Also record the Kalshi prop ladder over the same window as the sharp reference.

## 3. Prop pricing inefficiency: what the evidence says

| Claim | Evidence | Strength |
|---|---|---|
| retail prop overs are shaded: overs hit 1.4 pts below no-vig (NBA 1.7, NBA threes 2.5, NHL points/assists ~0) | upside.tools, 215,532 retail props | [vendor data], medium |
| retail-close CLV on unders is ~95% "real", on overs ~33% | Same, 49,769 unders and 53,495 overs that beat the close by 2+ pts | [vendor data], medium |
| Exchange closes with more volume are more trustworthy (Novig $1k+ traded: 134% real; ProphetX median prop only $55 traded) | Same | [vendor data]; implies **check Kalshi volume before trusting a Kalshi prop price** |
| A 3% real edge at even money is still behind 17% of the time after 1,000 bets | Same; consistent with the binomial arithmetic in our brief | math |
| Kalshi NBA closing price beats every model tried; model-plus-price does not improve on price | sports-quant: 1,556 Kalshi-priced games, 14,338 out-of-sample games | [data], unreviewed GitHub |
| Props "signal" disappears once DNPs settle like the market does | sports-quant pre-registered replication on 728 held-out games | [data], unreviewed |
| No peer-reviewed NBA player-prop efficiency study found | Searches (see sources) | gap |

Upside link: https://upside.tools/research/beat-closing-line-still-losing. sports-quant: https://github.com/RasmusCodes/sports-quant

Adjacent (game totals, not props): NBA totals look broadly efficient. One study finds an early-season over-bias in totals (Baryla et al., Finance Research Letters 2007): https://www.sciencedirect.com/science/article/abs/pii/S1544612307000177. Treat this as a weak seasonal prior only. (Abstract seen via search snippet only; not opened.)

**Lab takeaways:** (a) build retail prop fair lines from Kalshi ladders where volume is adequate, plus the over-tax adjustment; (b) favour unders and "teammate-beneficiary" props when the model, not retail's lag, provides the edge; (c) treat retail-overs CLV with a haircut in reports.

## 4. Minutes and usage redistribution methods

Public analytics writing on this is thin. Most of what search turns up is betting SEO. Those pages agree on the mechanism (next-highest-usage players and same-position backups absorb most of the freed usage) but offer **unsourced magnitudes**. Example: one claims a 22% to 27% usage jump for a shooting guard when a 28%-usage point guard sits: https://nbaplayerbets.com/articles/nba-usage-rate-prop-betting/ (**[anecdote/SEO]**, search snippet). Nylon Calculus showed Curry's teammates have lower usage and turnover rates with him on court than off, which is on/off evidence that load shifts (search snippet): https://fansided.com/2018/03/26/nylon-calculus-evolution-stephen-curry-pure-point-guard/. databallr has a free WOWY tool and (per search snippet) warns that on-off results are "useful context, not proof": https://databallr.com/wowy/DEN/2026/2026/regular/high/wowy/203932

### Recommended method (lab design, not an evidence claim)
1. **Minutes**: for team T and absent player A, take the season minutes distribution. Remove A's expected minutes (M_A). Allocate M_A to the remaining rotation players by `w_i ∝ positional_overlap(i, A) × recent_minutes_share_i`, and cap each player at about 40 minutes. Fit the overlap weights on historical games where A (or a similar role) missed, using `PlayerGameLogs` joined to the injury PDFs.
2. **Usage**: per-minute rates (points, FGA, AST, REB per 36) move with usage. Redistribute A's usage share in proportion to teammates' current usage, with a shrinkage factor fit on past absences. Rebounds shift mostly to the same position group.
3. **Shrink**: blend the WOWY estimate with the full-season baseline, weighting by sample size (games without A). A handful of games is very noisy.
4. **Output**: projected mean and distribution (Poisson or negative binomial for counts, normal for points with an empirical SD) leading to an over/under probability at retail's line, labelled **estimate**.
5. **Validate**: calibration on held-out absences (Brier and log loss), then CLV of paper-flagged bets against the Kalshi close and the retail close.

### nba_api endpoints useful here
Endpoint names from the nba_api table of contents (https://github.com/swar/nba_api/blob/master/docs/table_of_contents.md):
- Game logs: `PlayerGameLogs`, `PlayerGameLog`, `TeamGameLogs`, `LeagueGameLog`
- Box scores: `BoxScoreTraditionalV3` (minutes), `BoxScoreAdvancedV3`, `BoxScoreUsageV3`
- Rotations: `GameRotation` (in/out times per stint)
- On/off: `TeamPlayerOnOffDetails`, `TeamPlayerOnOffSummary`, `LeaguePlayerOnDetails`
- Lineups: `LeagueDashLineups`, `TeamDashLineups`
- Play-by-play: `PlayByPlayV3`
- Live (cdn.nba.com, not stats.nba.com): `ScoreBoard`, `BoxScore`, `PlayByPlay`, `Odds`
- Operational notes from the README (https://pypi.org/project/nba-api/; latest 1.12.0 dated 2026-10-24 per PyPI): stats.nba.com "throttles rapid requests". Sleep about 1 s between calls. It "does not respond to many cloud-hosting IP ranges" (AWS, GCP, Azure, Colab). The default timeout is 30 s. Run from the Mac, cache aggressively in DuckDB, and backfill overnight.

## 5. the retail book rules that matter for props [official]

From the retail book House Rules (Massachusetts filing, 2025-08-18): https://massgaming.com/wp-content/uploads/the retail book-House-Rules-8.18.25.pdf
- Participation: "if a Selection for a bet does not Participate in a specific Event, all bets on such Selection for that Event will be voided" (unless the market is labelled all-in, run-or-not or all-bets-action).
- "Error" (voidable) includes (ii) odds "meaningfully different ... from the odds offered in the United States for the same bet by sportsbooks similarly situated to the retail book", **except** clearly labelled promotions; and (iii) odds "materially inconsistent with the probability of the outcome" or "not been updated ... after changed circumstances related to the Event".
- So: boosts (promotions) are protected from clause (ii), while stale-after-news bets are exposed to (iii). This favours the brief's "boost scanner first, injury snipes as alerts" order.

## Sources
- https://official.nba.com/nba-injury-report
- https://www.nba.com/players/injury-report
- https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-02_11_15AM.pdf
- https://ak-static.cms.nba.com/referee/injury/Injury-Report_2025-12-21_05PM.pdf
- https://ak-static.cms.nba.com/referee/injury/Injury-Report_2025-12-22_05_00PM.pdf
- https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries
- https://massgaming.com/wp-content/uploads/the retail book-House-Rules-8.18.25.pdf
- https://upside.tools/research/beat-closing-line-still-losing
- https://github.com/RasmusCodes/sports-quant
- https://centaur.reading.ac.uk/34884/
- https://doi.org/10.1287/mnsc.2022.00456
- https://www.sciencedirect.com/science/article/abs/pii/S1544612307000177
- https://www.bettingonline.org/news/player-prop-limits-2026.html
- https://nbapropsbetting.com/articles/nba-injury-news-and-late-scratches/
- https://bettingnbaplayers.com/articles/nba-injury-impact-betting/
- https://nbabettingsystem.com/articles/nba-injury-impact-on-betting-lines/
- https://www.bettingonline.org/sports/basketball/nba-injuries/
- https://nbaplayerbets.com/articles/nba-usage-rate-prop-betting/
- https://fansided.com/2018/03/26/nylon-calculus-evolution-stephen-curry-pure-point-guard/
- https://databallr.com/wowy/DEN/2026/2026/regular/high/wowy/203932
- https://github.com/swar/nba_api/blob/master/docs/table_of_contents.md
- https://pypi.org/project/nba-api/
