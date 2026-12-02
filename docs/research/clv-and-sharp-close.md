# CLV against a sharp no-vig close: why it works, how to compute it, how to test it

Status: research note for M3 (`src/bk_lab/clv/`). Written 2026-12-02.
Evidence labels: **strong**, **medium**, **weak/unclear**. Vendor sources are marked [vendor].

## TL;DR: what to implement

1. **Per-bet CLV (the primary metric).**
   `clv_i = p_close_i * d_taken_i - 1`
   - `p_close_i` is the de-vigged probability of our selection at the sharp close.
   - `d_taken_i` is the decimal price we actually got. Use the boosted price for boosts.

   This is the same number as Buchdahl's `d_taken / d_close_fair - 1` and Unabated's `(p_close - p_taken)/p_taken`, because `p_taken = 1/d_taken`. It is the bet's EV, *if* the close is the true probability. Also store `clv_pts = p_close - 1/d_taken` (percentage points) and `clv_log = ln(d_taken * p_close)`; the log version aggregates well.
2. **Close source priority:**
   - Game lines (NBA/NHL/soccer ML, spreads, totals): Pinnacle close, de-vigged with the market default from `vig-removal.md`.
   - Props: a liquid exchange close (Kalshi/Polymarket mid) **only if the market traded at least about $1,000 pre-game**. Otherwise use the Pinnacle prop close if it exists, else a consensus. Flag every prop CLV with `close_quality` ∈ {sharp, exchange_liquid, exchange_thin, consensus_retail}.
   - Never grade overs against a retail book/retail close alone (see over tax).
3. **Line moves:** if our line differs from the close line (we took -3, it closed -3.5), take the close probability **at our line**. Use the sharp book's alternate line if it is offered. Otherwise convert with a fitted push/margin distribution for that sport and market. Calibrate that on our own data and label it an estimate. Never compare prices across different lines without this step.
4. **Significance test on CLV** (one-sample t-test, per strategy):
   - `t = mean(clv) / (sd(clv) / sqrt(n))`. Report n, mean, 95% CI = mean ± 1.96·se, and the share of bets with clv > 0.
   - Cluster by event when several bets share one game: either use cluster-robust standard errors or average the CLV within each event first.
   - Bets needed for t = 2: `n ≈ (2·sd/mean)^2`. With a per-bet CLV sd around 0.08-0.12 (estimate from Buchdahl's Pinnacle odds-movement data; replace with our own sd once we have data), a 2% mean CLV needs about **64-144 bets** and a 1% mean CLV about **256-576 bets**. With ~300 bets per strategy (the brief's target), the smallest edge we can detect at t ≥ 2 is about **0.9-1.4%**.
5. **Results-based check (secondary):** Buchdahl's yield sd is `sigma_yield = o_avg · sqrt(p(1-p)/n)`. At even money, per-bet sd ≈ 1, so a real 2% edge needs about **10,000 bets** to reach t = 2 on P&L alone, and 3% needs about 4,400. That is why CLV is the primary metric.
6. **Calibration of CLV itself (the guard against "CLV that isn't real"):**
   - Bucket bets by CLV and plot realised ROI against mean CLV, per strategy and per side (over/under).
   - Compute Upside's "share of CLV that was real": `(hit_rate - p_taken) / (p_close - p_taken)` for each bucket.
   - If overs show much less than 100% while unders sit near 100%, our close is biased for that market.

## Why CLV against a sharp close predicts long-run results

- **Buchdahl / Pinnacle, opening-to-closing ratio (strong for soccer 1X2):**
  - On 132,645 soccer matches, the opening/closing (fair) odds ratio predicted actual returns almost one-for-one: a ratio of 1.05 gave about 105% returns and 1.10 about 110%.
  - Teams that opened at 2.20 and closed at 2.00 won about 50% of the time. That is a +10% return at the opening price and 0% at the closing price.
  - Re-run on 158,092 matches and 474,278 odds gave "broadly the same" result.
  - Implication: the fair closing price is, on average, an unbiased estimate of the true probability, so `d_taken/d_close_fair` estimates EV.
  - Caveat: these are all Pinnacle-published analyses of Pinnacle's own soccer markets.
- **Calibration of Pinnacle closes:**
  - After margin removal, Pinnacle soccer odds of 2.00, 3.00 and 4.00 win about 50%, 33% and 25% of the time.
  - Pinnacle had the lowest log-loss among 23+ books on the 2022 World Cup (64 matches, which Buchdahl calls small) and on the 2019/20 EPL (380 matches, cited in his book).
  - Asian handicap closes: 7,629 matches, 22 divisions; expected and actual goal difference line up at 0.1-goal resolution.
- **Pinnacle as the arbiter:** Pinnacle's Head of Trading, Marco Blume, says beating the close is the reliable indicator of a long-term +EV bettor (quoted by Buchdahl, Pinnacle article; Pinnacle is not independent).
- **Data Golf (medium, independent practitioner):** EV estimated from Pinnacle's de-vigged lines and bet at other books tracked realised ROI about 1:1 (>2% EV bin: 4.5% expected vs 3.7% realised). The same test using the retail book as the reference gave 5.6% expected vs **-4.1%** realised. the retail book no-vig prices are not a usable "true probability".
- **Kaunitz, Zhong & Kreiner (arXiv 1710.02824) (medium):** see the summary below. Consensus closing odds were well calibrated, and prices above the consensus produced profits that matched the predicted accuracy.

### Counter-evidence and caveats

- **Whelan, "The Truth about Closing Line Value"** (blog, medium):
  - Data: NBA moneylines, 3,670 games (2022/23-2024/25), about 10 US books. His "close" is the **median retail close**, and his CLV is not de-vigged.
  - Results: several positive-CLV deciles still lost. The 9th decile averaged +5% CLV but only +0.2% profit; only the top decile made about 11.4%.
  - Lesson: **raw CLV against a retail median, with the vig still in, is not EV.** Use a sharp, de-vigged close, which matches Unabated's advice to subtract about 4.5% of vig when the close is not de-vigged.
  - Whelan also notes that early CLV on heavy NCAAB underdogs does not convert into profit.
- **Unabated** [vendor]: CLV is meaningful in efficient markets (NFL sides near kickoff), "at best an informed guess" in illiquid ones (WNBA, early-season non-conference NCAAB), and Andrews says CLV "doesn't mean anything in props". Unabated calls CLV "a comfort, not a crutch."
- **Arbitrage flows can push Pinnacle's close the wrong way:** a secondary source says Buchdahl has noted this. Weak; we could not open the original.
- **Upside** [vendor, medium]:
  - Against a retail book close, bets beating the close by 2+ points converted only **33%** of their CLV into results on overs (53,495 bets), vs **95%** on unders (49,769 bets).
  - Against a Novig exchange close: 142% on overs (2,856 bets) and 109% on unders (4,612 bets).
  - Exchange closes with under $1,000 traded were unreliable: ProphetX 47-52% "real", Novig 79% with wide error bars.

## How to compute CLV (prob-based vs price-based)

| Name | Formula | Units | Notes |
|---|---|---|---|
| Price/EV CLV (primary) | `p_close · d_taken - 1` = `d_taken / d_close_fair - 1` | fraction of stake | Buchdahl's ROI form; equals EV if the close is true |
| Unabated "%" | `(p_close - p_taken) / p_taken` | fraction | Algebraically the same as the row above |
| Probability points | `p_close - 1/d_taken` | pp | Upside's unit. Note `1/d_taken` includes the vig, so this is not de-vigged on our side, which is correct: we pay the price we took |
| Log CLV | `ln(d_taken · p_close)` | log-return | Symmetric; best for averaging across odds ranges |
| Line CLV | `close_line - taken_line` | points | Diagnostic only; convert it to probability before aggregating |

Rules:
- `p_close` must be de-vigged, from the same book and same timestamp, with both sides present.
- `d_taken` is our actual price, including boosts.
- Record `close_ts`. For NBA/NHL use the last snapshot before the scheduled start; if the gap to the start is more than 10 min, flag it.
- For boosts, CLV measures the boost's EV against the sharp close, which is what we want.

## Significance testing

**CLV t-test (primary).** Treat each bet's `clv_i` as one observation.
- Statistic: `t = mean(clv) / (sd(clv)/sqrt(n))`, with a one-sided p-value from Student's t with df = n-1.
- Why it converges fast: the per-bet sd of CLV is about 0.1, while the per-bet sd of P&L is about 1, roughly 10x smaller. This is the reason CLV is the primary metric. The bets-needed figures below are our own arithmetic.

| Mean CLV | sd 0.08 | sd 0.12 | Results-only (sd ≈ 1, even money) |
|---|---|---|---|
| 1% | 256 | 576 | 40,000 |
| 2% | 64 | 144 | 10,000 |
| 3% | 28 | 64 | 4,444 |
| 5% | 10 | 23 | 1,600 |

These are bets needed for t = 2, from `n = (2·sd/mean)^2`.

Where the sd values come from:
- Buchdahl measured opening-to-closing odds-ratio sd at about 0.12 over all prices (162,672 soccer matches) and about 0.08 at odds near 1.90. Movements are larger at longer odds; sd grows roughly with log(odds).
- Our bet-to-close movement will usually be smaller than open-to-close because we bet later. **Measure sd from our own data after about 50 bets** and recompute these thresholds.
- Consistency check: Buchdahl says (in a post quoted by a secondary source) that one tipster's closing-line beat could have been proven with "only 65 bets", and a secondary blog attributes a "~50 bets at 5% CLV" rule of thumb to him. Both are consistent with the table but are **weak** as citations.

Brief consistency checks (our arithmetic):
- A 3% real edge at even money has z = 0.03·sqrt(1000)/1.0 ≈ 0.95 after 1,000 bets, so it is behind about 17% of the time. This matches the brief and Upside's 17%.
- Brief target: t ≥ 2 after 300 bets with a CLV sd of about 0.08 requires mean CLV ≥ 0.92%.

**Buchdahl's results-based t-score (secondary check).**
- Inputs: n bets, ROI r (decimal), average odds o. His formula image did not render in our fetch, but the components are the yield sd from his volume/value article, `sigma = o·sqrt(p(1-p)/n)` with `p = (1+r)/o`.
- Statistic: `t ≈ r / sigma = r·sqrt(n) / (o·sqrt(p(1-p)))`. It scales with sqrt(n), and the same ROI at longer odds is weaker evidence.
- Buchdahl's worked example: 1,000 bets at odds 2.0 with 5% EV gives p = 0.525 and sigma = 3.16%, so z = 1.58.

**Other tests from Buchdahl:**
- Bayesian caveat: after about 700 bets, a t-test p of about 3% can still mean less than a 10% posterior chance of a true 110% ROI under sceptical priors (Pinnacle "Assessing betting skill"; title and snippet only). Use a sceptical prior when reporting results-based "edges".
- Wald-Wolfowitz runs test: detects manipulated or non-random win/loss sequences. It is not needed for our own logs, but it is useful for vetting tipsters or feeds.

**Multiple-testing guard.** We will test many strategy × market cells. Report how many cells were tested, and either use Bonferroni/Holm or require t ≥ 3 before calling an edge in a cell picked after the fact.

## Efficiency of closing lines

- Soccer 1X2 / Asian handicap at Pinnacle: highly efficient on average (see above; strong but Pinnacle-published).
- Kaunitz et al.: the closing consensus of 32 books on 479,440 games was close to calibrated, with a small offset α (about 0.034 home, 0.057 draw, 0.037 away) needed to map the consensus probability to observed frequency.
- Golf matchups: Pinnacle's close is close to calibrated and is the best book (Data Golf; blind return at Pinnacle -3.31% vs about -7% at the retail book and bet365).
- NBA game totals: "generally very efficient", except that Week 1 unders hit 58.2% over 2009-2012 (Girdner et al. 2013, *J. Prediction Markets*; abstract).
- Props: weak evidence of efficiency, and vendor sources say retail prop closes are biased toward overs (see `consensus-and-over-tax.md`).
- Kalshi: prices become more accurate approaching the close but show an FLB (Bürgi, Deng & Whelan; 300k+ contracts; abstract/summary only).
- NFL Kalshi vs the retail book: an undergraduate thesis on 285 games found Kalshi slightly more accurate, only marginally significant, and the gap disappeared after controlling for quoting method (weak).

## Kaunitz, Zhong & Kreiner (2017), arXiv:1710.02824: summary

**Data and method**
- Closing odds from 32 books, 479,440 football games, 818 leagues, 2005-2015.
- Consensus `p_cons = 1/mean(odds)` across at least 3 books (note: an average of odds, not of probabilities, and not de-vigged).
- Bet rule: bet when `max(odds) > 1/(p_cons - 0.05)`.

**Results**

| Test | Bets | Accuracy | Return | Significance |
|---|---|---|---|---|
| Historical sim at closing odds | 56,435 | 44.4% (expected 45.9%) | +3.5% | 10.8 sd above random-bet baseline |
| Sim on prices 1-5 h pre-match | 6,994 | 47.6% | +9.9% | 4.8 sd |
| Paper trading | 407 | n/a | +5.5% | n/a |
| Real money, $50 stakes | 265 | n/a | +8.5% | n/a |
| Paper + real combined | 672 | n/a | **+6.2%** ($2,086) | **p = 0.089, only 1.34 sd: not significant at 5%** |

- About 30% of displayed opportunities had already moved by the time the operator acted.
- Bookmakers then "severely" limited the accounts: stake caps and manual review.

**Lessons for us**
- The live sample was not statistically significant on results alone. 672 bets is far too few for P&L, which is why we use CLV.
- Opportunities decay within minutes.
- Limits arrive within months. A retail sportsbook account is often the scarce resource.
- The method is a mean-odds consensus. A sharp-weighted, de-vigged consensus should be better (see the consensus note).

## Exchanges (Kalshi / Polymarket / Betfair) as the close for props

- **Why use them:** in Upside's data [vendor], exchange prop closes had a small over tax (Kalshi 0.3 pts on 21,201 props, Novig 0.3 on 6,312) vs the retail book at 1.4 on 215,532. Graded against a Novig close, CLV on both sides was "real" (≥100%). Exchanges also show less FLB than bookmakers in UK horse racing (Smith, Paton & Vaughan Williams 2006).
- **Liquidity caveats (important):**
  - Polymarket NBA, Feb-Mar 2026 (173 games): player props averaged **13.3 trades and $253 volume per market**, vs about $1.43M for moneylines. Median pre-game bid-ask spread was 392 bps across markets, and 76.9% of arbitrage episodes could not fill $100 at top of book (Cheng, Yang & Zou, arXiv 2605.00864).
  - Upside [vendor]: exchange closes with under $1,000 traded were unreliable. The median ProphetX prop had $55 traded; 62% of Novig props had at least $1,000.
  - Kalshi launched NBA props for only about 50 players with a $10k per-trade cap (Front Office Sports, via search snippet; date unclear; weak).
- **How to use them:**
  1. Take the probability from the **mid of best bid/ask** at the close, not the last trade. Require spread ≤ 4c (a starting threshold; tune it) and resting depth ≥ $X at top of book.
  2. Store `volume_traded_pregame` and `spread` with every exchange close.
  3. If the market is thin, set `close_quality = exchange_thin` and exclude it from the headline CLV t-test (report it separately).
  4. Treat cheap contracts (<10c) with suspicion because of the FLB (Bürgi et al.).
  5. Polymarket and Kalshi binary prices are already roughly vig-free at the mid, so do not de-vig them a second time. Fees apply to executions, not to the mid.
- **Betfair:** not available to US users. Useful only as a historical benchmark (e.g. soccer) if free data exists. Smith et al. 2006 support its lower bias.

## Open questions for the operator (not blocking)

- Whether to buy historical prop closes (The Odds API) to calibrate the over tax and CLV-reality faster. This is a paid decision, so ask before buying.

## Sources

- Buchdahl, J. *What can closing odds tell us about profit expectation?* Pinnacle: https://www.pinnacle.com/betting-resources/en/betting-strategy/what-can-closing-odds-tell-us-about-profit-expectation/xqp2jmbsbhbwep88 (opened via page JSON)
- Buchdahl, J. *How to solve a problem like efficiency (part one)*, Pinnacle: https://www.pinnacle.com/betting-resources/en/educational/how-to-solve-a-problem-like-efficiency-part-one/rn8j5rnqj2p8t68p (opened)
- Buchdahl, J. *How to test the credibility of a tipster's record*, Pinnacle: https://www.pinnacle.com/betting-resources/en/betting-strategy/how-to-test-the-credibility-of-a-tipsters-record/k2s22nq86vuu67ba (opened)
- Buchdahl, J. *To bet high volume or high value?*, Pinnacle: https://www.pinnacle.com/betting-resources/en/educational/to-bet-high-volume-or-high-value-that-is-the-question/ueh2jtz9rg3cf84e (opened; yield sd formula)
- Buchdahl, J. *Shocks and upsets: comparing the efficiency of bookmakers during the 2022 World Cup*, Pinnacle: https://www.pinnacle.com/betting-resources/en/educational/shocks-and-upsets-comparing-the-efficiency-of-bookmakers-during-the-2022-world-cup/jhq2uv939h2td49a (opened)
- Buchdahl, J. *How good are Pinnacle's Asian Handicap markets?*: https://www.pinnacle.com/betting-resources/en/Betting-Strategy/how-good-are-pinnacles-asian-handicap-markets/ZM62P4GDR62NGX8N (opened)
- Pinnacle, *Assessing betting skill: Bayesian vs frequentist*: https://www.pinnacle.com/en/betting-articles/educational/assessing-betting-skill-bayesian-vs-frequentist/YNL2722PUAZM4Q8Q (search snippet only)
- Buchdahl, J. *Wisdom of the Crowd* 2nd ed.: https://www.football-data.co.uk/The_Wisdom_of_the_Crowd_updated.pdf (opened)
- Kaunitz, L., Zhong, S., Kreiner, J. (2017). *Beating the bookies with their own numbers.* arXiv:1710.02824: https://arxiv.org/abs/1710.02824 (PDF opened)
- Unabated, *Getting Precise About Closing Line Value* [vendor]: https://unabated.com/articles/getting-precise-about-closing-line-value (opened)
- Upside, *Beat the closing line, still losing* [vendor]: https://upside.tools/research/beat-closing-line-still-losing (opened)
- Whelan, K. *The Truth about Closing Line Value* (blog): https://www.karlwhelan.com/?p=2595 (opened)
- Data Golf, *How sharp are bookmakers?*: https://datagolf.com/how-sharp-are-bookmakers (opened)
- Girdner, C. et al. (2013). *Early Season NBA Over/Under Bias.* J. Prediction Markets 7(2): https://ideas.repec.org/a/buc/jpredm/v7y2013i2p1-9.html (abstract)
- Cheng, G., Yang, J., Zou, H. (2026). *Arbitrage Analysis in Polymarket NBA Markets.* arXiv:2605.00864: https://arxiv.org/html/2605.00864v1 (opened)
- Bürgi, C., Deng, W., Whelan, K. *Makers and Takers: The Economics of the Kalshi Prediction Market*: https://www.ifo.de/en/cesifo/publications/2025/working-paper/makers-and-takers-economics-kalshi-prediction-market (abstract/search summary only)
- Cotti, D. (2026). *Prediction Markets vs. Sportsbooks: NFL Forecast Accuracy* (CMC thesis): https://scholarship.claremont.edu/cmc_theses/4214 (abstract)
- Smith, Paton, Vaughan Williams (2006), Economica: https://ideas.repec.org/a/bla/econom/v73y2006i292p673-689.html (abstract)
- Front Office Sports, *Kalshi adds NBA prop markets*: https://frontofficesports.com/kalshi-adds-nba-prop-markets-as-betting-crackdowns-surge/ (search snippet only)
- Secondary/weak: Buchdahl "65 bets" quote and "~50 bets" rule of thumb via https://pod-d614f9k2t-pod-team.vercel.app/blog/closing-line-value--clv-demystified-by-expert-joseph-buchdahl (search snippet only)
