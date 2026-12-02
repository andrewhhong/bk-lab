# Consensus fair prices from multiple books, and the prop "over tax"

Status: research note for M2 (`src/bk_lab/fair/consensus.py`, `fair/over_tax.py`). Written 2026-12-02.
Evidence labels: **strong**, **medium**, **weak/unclear**. Vendor sources are marked [vendor].

## TL;DR: what to implement

1. **Consensus = weighted log-odds pool of per-book de-vigged probabilities.** Never average raw odds.
   - Formula: `logit(p_fair) = sum_b w_b · logit(p_b) / sum_b w_b` over books b that quote the market within the staleness window (for example ≤ 10 min old pre-game). Each `p_b` is de-vigged within book b using the default method from `vig-removal.md`.
   - Never include the book we are betting into (the retail book) in its own fair line.
2. **Starting weights** (priors to be re-fit; these are judgement, not measured):

   | Source | Starting weight |
   |---|---|
   | Pinnacle | 1.0 |
   | Other market makers (Circa, BetCRIS) | 0.5-0.8, if we ever get free access |
   | Liquid exchange (Kalshi/Polymarket mid) | `1.0 · min(1, traded_usd / 1000)` |
   | Retail books (FanDuel, bet365, BetMGM, ...) | 0.1-0.2 each |
   | Known copy books | 0. They add no information (Data Golf found BetOnline and 5Dimes mostly follow Pinnacle) |

3. **Fit the weights per sport × market family** by minimising log-loss of the consensus against **(a) the later Pinnacle/exchange close** (fast, plenty of data) and **(b) outcomes** (slow, unbiased). Use non-negative weights with L2 shrinkage toward the priors. This mirrors Unabated's stated approach (weights calibrated per sport on "how quickly and accurately each source reaches the closing line" [vendor, method not public]).
4. **Over-tax correction for props priced off retail books.** Shift the no-vig over probability down in logit space by a per-(book, sport, stat) offset `delta_g`. Estimate `delta_g` from our own graded props, with hierarchical shrinkage toward a sport-level and then a global prior. Seed the prior from Upside's the retail book numbers (NBA about 1.7 pp, NHL about 0.3 pp) [vendor]. Details are in "Over tax: proposed correction" below.
5. **Sample-size reality:** detecting a 1.4 pp over tax at t = 2 needs about **5,100 graded props per cell**, from `n = (2·0.5/0.014)^2`. So start with one pooled NBA delta, split by stat only once the data supports it, and keep the Upside prior until then.

## Part A: consensus fair price

### Evidence on which books carry information

- **Pinnacle is the sharpest single source** for soccer and golf (strong-medium; see `clv-and-sharp-close.md`).
  - Data Golf: Pinnacle's de-vigged lines predicted ROI at other books about 1:1.
  - the retail book did not: >2% EV bin 5.6% expected vs -4.1% realised.
  - Bet365 and Betcris priced independently. BetOnline and 5Dimes mostly followed Pinnacle, and Bovada followed bet365.
  - Pinnacle moved 54.7% of the way toward Betcris's opener at a 5% disagreement. Some market makers lead Pinnacle (Data Golf, golf only).
- **Market makers vs retail books** (industry descriptions, medium/weak):
  - Market makers (Pinnacle, BetCRIS, Circa) run low margins, take sharp action and discover prices.
  - Retail books source lines from feeds or market makers, then manage risk with limits, higher hold and restrictions on winners (SCCG Management, a gaming consultancy, not primary data).
  - Implication: retail quotes mostly add noise or stale prices, not information. Give them a low weight, except where a retail book is known to lead (to be measured).
- **Upside on game-line leadership** [vendor, medium]: how far the market moved toward a book's early disagreement by the close.

  | League | Games | Result |
  |---|---|---|
  | NBA | 1,322 | Polymarket 49%, FanDuel 44%, Kalshi 33% |
  | NHL | 1,438 | Polymarket 64%, Kalshi 45%, FanDuel 28%, the retail book **-19%** |
  | MLB ML | 2,455 | Novig 76% |

  The NHL the retail book figure means the market moved *away* from the retail book's disagreements. Pinnacle was not reported in the excerpt we read, and exchange history only goes back to mid-2026.
- **Upside "Matt's Prop Weights"** [vendor]: about 60% weight on exchanges (Novig, Kalshi, ProphetX) for props. These are proprietary and unvalidated by us.
- **Kaunitz et al. 2017 (arXiv 1710.02824)** (medium):
  - An *unweighted* consensus `1/mean(odds)` over 3-32 books was well calibrated on 479k games after a small offset (α ≈ 0.034/0.057/0.037 for H/D/A).
  - Betting max-odds outliers beyond `1/(p_cons - 0.05)` was profitable in simulation.
  - Even a crude consensus works for soccer 1X2. A sharp-weighted, de-vigged version should do no worse, but **we have not tested that; it is a hypothesis.**
- **Data Golf** found an optimal blend of about 45% model / 55% books overall, rising to 60-65% books in 2020 PGA bets. This gives a precedent for log-odds blending of independent forecasts with fitted weights (golf, medium).

### Concrete consensus algorithm (v1)

```
for each (event, market, line) at snapshot time t:
    quotes = latest quote per book with ts >= t - staleness
    for each book b: p_b = devig(quotes_b, method=default_for(market))   # both sides, same book, same ts
    w_b = weight[sport, market_family, b] * liquidity_factor_b * staleness_decay(t - ts_b)
    drop b == target_book (retail)
    if sum(w_b) < W_MIN: mark fair line "low_confidence"
    p_fair = sigmoid( sum(w_b * logit(p_b)) / sum(w_b) )
    store p_fair, contributing books, weights, method, label="estimate"
```

Details:
- `staleness_decay(dt) = 0.5 ** (dt / half_life)`. Start with a 10-minute half-life pre-game; ESPN, Pinnacle and Kalshi snapshot cadence is 5-15 min.
- Liquidity factor: 1 for Pinnacle. For exchanges, `min(1, traded_usd/1000)` (Upside threshold [vendor]), set to 0 if the bid/ask spread is > 6c.
- Line mismatch: only pool books at the **same line**. If Pinnacle is at 224.5 and Kalshi at 225.5, either pool only same-line quotes, or first move each to a common line with a fitted line-to-probability slope (estimate). Do the latter only once we have that slope.
- Report dispersion: weighted sd of `logit(p_b)`. High dispersion means a less reliable fair line, which can feed the edge threshold.

### Fitting weights (M2/M6)

- **Objective:** minimise `sum log_loss(y, p_fair)`, where y is the later sharp close (de-vigged Pinnacle or a liquid exchange mid) or the outcome. Constraints: `w_b ≥ 0`, Pinnacle fixed at 1 as the scale, L2 penalty `λ·||w - w_prior||²`.
- **Validation:** walk-forward by date, never random splits (point-in-time rule). Compare consensus vs Pinnacle-only vs equal-weight on held-out log-loss and Brier. Keep the consensus only if it beats Pinnacle-only by a bootstrap CI that excludes 0.
- **Copy-book detection:** regress each book's price changes on Pinnacle's lagged changes. If R² > 0.95 with a lag, set its weight to 0.

## Part B: the prop "over tax"

### Evidence

- **Upside, "Beat the closing line, still losing"** [vendor; medium; no code or full method published; headline 252k props vs per-book counts summing to about 737k is unexplained].

  Over tax = how many percentage points less often overs hit than their no-vig price implied, by book:

  | Book | Over tax (pp) | Props |
  |---|---|---|
  | Caesars | 2.3 | 11,259 |
  | the retail book | **1.4** | 215,532 |
  | BetRivers | 1.3 | 70,443 |
  | Hard Rock | 1.2 | 118,493 |
  | FanDuel | 1.1 | 63,256 |
  | bet365 | 0.8 | 230,965 |
  | Kalshi | 0.3 | 21,201 |
  | Novig | 0.3 | 6,312 |

  - the retail book by sport: MLB 2.1, NFL 1.9, **NBA 1.7, NHL 0.3**.
  - the retail book by stat: NBA threes 2.5, NBA PRA 1.8, NBA rebounds 1.7, NFL rushing attempts 3.7. NHL points and assists showed about 0 across 20k+ props each.
  - CLV reality against a retail book close (bets beating the close by 2+ pts): overs 33% (53,495), unders 95% (49,769).
  - Upside's suggested correction is to subtract about 3% EV from sportsbook-priced overs, less for NHL and more for NFL rushing. That is a rule of thumb.
- **Academic, totals markets (game totals, not props):**
  - Paul & Weinbach (2005, *J. Econ. & Finance*): bettors overbet overs in college and arena football totals, "similar to" pro football and basketball totals markets. The bias depends on the informed/uninformed mix and on limits (abstract; strong as a behavioural finding, but "overbet" means betting volume, not hit rate).
  - Paul & Weinbach (2009, *J. Gambling Bus. & Econ.*), 22 European soccer leagues: bettors prefer overs, and **betting overs loses more than twice as much as betting unders**, with returns significantly different from fair (abstract; medium).
  - Girdner et al. (2013): NBA totals efficient overall, but Week 1 unders hit 58.2% in 2009-2012 (abstract; small, seasonal).
- **Contrary evidence:** Wornow (2026, CMC undergraduate thesis), using FanDuel NBA prop closes for 178 players, 2022-2025, found "no consistent directional bias" in deviations from the closing line. It measures deviation from the *line*, not hit rate versus no-vig price, so it is not a direct test (weak).
- **Unabated** [vendor]: "no book is truly sharp" on props, and CLV "doesn't mean anything in props".
- **Overall:** the over tax at retail books is **plausible and consistent with decades of totals-market behaviour (overs overbet), but the magnitude evidence for props is vendor-only.** Treat 1.4-1.7 pp as a prior, not a fact.

### Over tax: proposed correction (testable)

**Model.** For prop market g = (book, sport, stat_type), with no-vig over probability `q` (computed with our default de-vig from that book's over/under pair):

`logit(p_over_true) = logit(q) - delta_g`, and `p_under_true = 1 - p_over_true`

- `delta_g > 0` means overs are overpriced. In probability terms, near q = 0.5 the tax ≈ `delta_g · q(1-q)`, so 1.7 pp ≈ delta 0.068.
- Extended version (fit once n is large): `logit(p_over_true) = a_g + b_g · logit(q)`. Here `b_g` captures FLB-style miscalibration within props, and `a_g = -delta_g` at b = 1. Test H0: a = 0, b = 1.

**Hierarchical shrinkage** (simple empirical Bayes; no MCMC needed for v1):

`delta_g = (n_g · d̂_g + k · delta_parent) / (n_g + k)`, with parents chained stat → sport/book → book → global.
- `d̂_g` is the cell's maximum-likelihood offset: a 1-parameter logistic regression with `logit(q)` as an offset.
- `k ≈ 2,000` props as a starting value. Tune k by walk-forward log-loss.
- Global prior: sport-level values from Upside for the retail book (NBA 0.068, NHL 0.012, MLB 0.084, NFL 0.076 in logit units). These are converted from pp at q ≈ 0.5 and labelled vendor priors.

**Data we need** (all free):
1. The no-vig over/under at a fixed time for each retail book prop (Action Network retail feed, already used by the operator's assistant), plus the close.
2. The result from box scores (`nba_api`, ESPN). Exclude pushes on integer lines.
3. The same for exchange props where they exist (Kalshi/Polymarket), as a control. The exchange delta should be about 0 if Upside is right.

**Tests (pre-registered, so we cannot cherry-pick):**
1. **Primary:** mean residual `r = 1{over hit} - q` on the retail book overs, with a t-test and 95% CI. H1: mean r < 0. Do the same for unders, which should be about 0. Needs about 5,000 props for 1.4 pp at t = 2. Pool all NBA prop types for the first test.
2. **Out-of-sample log-loss:** walk-forward. Corrected vs uncorrected probabilities on held-out weeks, with a bootstrap CI on the difference.
3. **CLV reality by side** (Upside's metric): `(hit_rate - p_taken) / (p_close - p_taken)` by side, before and after correcting the close. The correction should bring overs toward about 100%.
4. **Control:** delta fitted on exchange props should have a CI including 0. If it doesn't, our pipeline or grading has a bug, or exchanges are biased too.
5. **Stability:** re-estimate monthly, since FLB-type biases drift (Smith & Vaughan Williams 2010). Alert if delta moves outside its prior CI.

**How it is used in the scanner:**
- If the fair line comes only from retail prop prices, apply delta, which lowers the fair probability for the over and raises it for the under.
- If a liquid exchange or Pinnacle prop price dominates the consensus weight (> 0.5 of total weight), apply only the residual delta fitted for that source (expected to be about 0).
- Always label the result `fair_prob (estimate; over-tax adj delta=…)`.

**Expected effect (our arithmetic):** at q ≈ 0.5 and a -110 price, a 1.7 pp tax is worth about 3.2% of EV (0.017 × 1.909), so a scanner-reported +3% EV the retail book over becomes about -0.2%. A retail book under at a "+1%" flag becomes about +4% *if* the tax is real and the under is priced off the same no-vig pair. The direction for unders depends on how the retail book splits the margin, so verify it with test 1 on unders before relying on it.

## Sources

- Upside (Downs, M., 2026-10-27), *Beat the closing line, still losing* [vendor]: https://upside.tools/research/beat-closing-line-still-losing (opened)
- Unabated, *Unabated Line* [vendor]: https://unabated.com/tools/core/unabated-line (opened)
- Unabated, *Getting Precise About Closing Line Value* [vendor]: https://unabated.com/articles/getting-precise-about-closing-line-value (opened)
- Data Golf, *How sharp are bookmakers?*: https://datagolf.com/how-sharp-are-bookmakers (opened)
- Kaunitz, Zhong, Kreiner (2017), arXiv:1710.02824: https://arxiv.org/abs/1710.02824 (PDF opened)
- SCCG Management, *Market Maker vs Retail Sportsbook Business Models* (consultancy article): https://sccgmanagement.com/areas-of-expertise/2024/01/10/market-maker-vs-retail-sportsbook-business-models-and-the-impact-of-price-discovery/ (opened)
- Paul, R., Weinbach, A. (2005). *Bettor preferences and market efficiency in football totals markets.* J. Econ. & Finance 29(3): https://ideas.repec.org/a/spr/jecfin/v29y2005i3p409-415.html (abstract)
- Paul, R., Weinbach, A. (2009). *Are Behavioral Biases Consistent Across the Atlantic? The Over/Under Market for European Soccer.* J. Gambling Bus. & Econ. 3(2): https://econpapers.repec.org/RePEc:buc:jgbeco:v:3:y:2009:i:2:p:89-101 (abstract)
- Girdner, C. et al. (2013). *Early Season NBA Over/Under Bias.* J. Prediction Markets 7(2): https://ideas.repec.org/a/buc/jpredm/v7y2013i2p1-9.html (abstract)
- Wornow, B. (2026). *Betting on Performance* (CMC thesis): https://scholarship.claremont.edu/cmc_theses/4171 (abstract)
- Smith, M., Vaughan Williams, L. (2010), IJF 26(3) (bias drifts over time): https://econpapers.repec.org/RePEc:eee:intfor:v:26:y::i:3:p:543-550 (abstract)
- Cheng, Yang, Zou (2026), *Arbitrage Analysis in Polymarket NBA Markets*, arXiv:2605.00864 (prop liquidity): https://arxiv.org/html/2605.00864v1 (opened)
