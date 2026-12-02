# Vig removal (de-vigging) methods for the fair-line engine

Status: research note for M2 (`src/bk_lab/fair/`). Written 2026-12-02.
Evidence labels: **strong** (large-sample, multiple sources), **medium** (one good study or consistent practitioner evidence), **weak/unclear** (vendor, small sample, or secondary citation only).

## TL;DR: what to implement

1. Implement all six methods behind one interface: `devig(prices: list[decimal_odds], method) -> list[prob]`. Each takes the full set of mutually exclusive outcomes of one market at one book at one timestamp. Inputs are decimal odds. Write implied probabilities as `pi_i = 1/O_i`, booksum `S = sum(pi_i)` and margin `M = S - 1`.
2. **Default per market type** (all outputs are estimates, so label them as such):

   | Market | Default | Also compute / report | Why |
   |---|---|---|---|
   | 2-way, near even (spreads, totals, ~-105/-115) | **power** | multiplicative | All methods agree to about 0.1 pp here (worked example below), so the choice barely matters. Power never goes negative and leans toward longshots. |
   | 2-way, lopsided (NBA/NHL ML, -300/+250 and beyond) | **power** | Shin (which equals additive for 2-way) | Multiplicative ignores favourite-longshot bias (FLB). Power and Shin both move margin onto the longshot. |
   | 3-way soccer 1X2 (incl. Liiga/NHL regulation 3-way) | **power** | Shin, odds-ratio | Best or tied-best log-loss on 90k matches (Goto et al. 2026). Near-zero yield on 137k Pinnacle closes (Buchdahl, "logarithmic" = power). |
   | Outrights/futures (n >> 3) | **Shin** or power | multiplicative as a sanity bound | Shin was built for many-runner markets. Multiplicative overstates longshots. |
   | Player props at retail books (2-way O/U, 7-10% hold) | **power + side-specific over-tax adjustment** | multiplicative | No symmetric method can capture a side-specific bias. See `consensus-and-over-tax.md`. Prefer an exchange or sharp price when one is liquid. |
3. With low-margin sharp books (Pinnacle about 2-3%), the method matters very little. On Pinnacle 1X2, mean log-loss is 1.00449 (multiplicative) vs 1.00430-1.00432 (Shin/power). On high-margin books it matters more: Interwetten is 1.00575 vs 1.00455. **Spend effort on the source of the price, not the de-vig method.** (Goto, Takeishi & Yairi 2026, Table 1.)
4. Store the method name with every fair probability (`fair_method` column). Then M2's calibration check can compare methods on our own data (log-loss/Brier by market type) instead of relying on the literature.
5. Unit-test against the worked vectors in the "Test vectors" section below. Two of them reproduce published numbers: Buchdahl's odds ratio c = 1.17, and his WPO round-trip to fair odds 1.5/5/7.5.

## The methods (formulas ready to implement)

Notation: `O_i` = decimal odds, `pi_i = 1/O_i`, `S = sum pi_i > 1`, `M = S - 1`, `n` = number of outcomes, `p_i` = fair probability with `sum p_i = 1`.

### 1. Multiplicative / proportional / "basic normalisation"
`p_i = pi_i / S`. Closed form.
- Assumes the margin is spread in proportion to each implied probability, so it has **no FLB adjustment**.
- Evidence: Buchdahl's test on 136,876 Pinnacle 1X2 closes (2007-2016) found a level-stakes yield of **-0.56%** when betting every outcome at these "fair" odds. The other methods came in near 0%. So multiplicative leaves too little margin on longshots. (Buchdahl, *Wisdom of the Crowd*, 2nd ed.)
- Goto et al. 2026 found it had the worst log-loss for all 5 books tested.
- Data Golf uses it for golf matchups and argues it is adequate for 35-65% probabilities (practitioner, medium).

### 2. Additive (equal margin subtracted)
`p_i = pi_i - M/n`. Closed form.
- It **can return negative probabilities** for longshots, so guard and reject when that happens (R `implied` docs).
- **For n = 2 it is identical to Shin** (stated in R `implied` docs; we verified it numerically, see test vectors).
- Clarke, Kovalchik & Ingram (2017) discuss additive, multiplicative and power as the three basic families.

### 3. Power ("logarithmic function" in Buchdahl)
`p_i = pi_i ** k`, solve for `k > 1` such that `sum p_i = 1`.
- **Root-finding** in one variable: `f(k) = sum pi_i**k - 1` is monotone decreasing in k, so use bisection or Brent on [1, 10].
- Buchdahl writes the forward model as `x_i = p_i ** n` with `n < 1`, so his `1/n` is our `k`.
- It never goes outside (0, 1), and it shortens longshots more than favourites, which builds in FLB (Clarke et al. 2017 abstract; Vovk & Zhdanov 2009).
- Clarke's working paper gives an approximation `k ≈ log(n·R)/log(n)` for return-to-gambler R. Use the exact root instead.
- Evidence: Buchdahl's Pinnacle 1X2 test gave a yield of **+0.07%**, nearly identical to WPO, with a slight positive drift. That suggests power slightly over-corrects FLB in soccer. Goto et al. 2026 had power best or tied-best among the classical methods for 4 of 5 books.

### 4. Shin (1991, 1993)
Model: a fraction `z` of the money comes from insiders who know the outcome, and the book sets prices to maximise profit. The Jullien & Salanié (1994) solution (as reproduced in Egidi, Pauli & Torelli 2018, eq. 2.2) is

`p_i(z) = ( sqrt( z^2 + 4(1 - z) * pi_i^2 / S ) - z ) / ( 2(1 - z) )`

Solve for `z` in [0, 1) such that `sum p_i(z) = 1`. The sum is monotone in z, so use bisection or Brent on [0, 0.5]. Return `z` too: it is a useful diagnostic, since higher z means the book is pricing in more informed money.
- **2-way closed form** (Karimov et al. 2025, sec. 2.3.5): `s = pi_1 + pi_2`, `d = pi_1 - pi_2`, `z = (s-1)(d^2 - s) / (s(d^2 - 1))`. Plug that z into the formula above. We verified it numerically against the root-finder.
- Evidence: Štrumbelj (2014, IJF 30(4):934-943) is widely cited as showing that Shin beats basic normalisation and regression approaches on RPS. Egidi et al. 2018 cite this, as do Cain et al. (2002, 2003) and Smith et al. (2009). *We could not open Štrumbelj's paper itself; this claim rests on secondary citations (medium).*
- In Goto et al. 2026, numerical Shin ≈ power, both better than multiplicative.
- A La Liga study (Annals of OR 2022, via search snippet only, *weak*) reports that both normalisation and Shin still show a favourite bias in that league.

### 5. Odds ratio (Cheung; in Buchdahl)
Assume each true probability maps to the book probability by a constant odds ratio `c`: `OR(pi_i, p_i) = pi_i(1-p_i) / (p_i(1-pi_i)) = c`. Inverting gives

`p_i = pi_i / (c + pi_i - c*pi_i)`. Solve for `c > 1` such that `sum p_i = 1`, using bisection on [1, 10].
- Buchdahl's 3-way example gives c = 1.17, which matches our implementation.
- Evidence: yield of **-0.20%** on Pinnacle 1X2, with a mild negative drift over 410k odds. Buchdahl reads this as "slightly underestimates the strength of FLB". In his value-betting test on best-market prices, however, odds ratio matched expected returns best; he notes this could be chance.

### 6. Margin Weights Proportional to the Odds (WPO, Buchdahl)
Each outcome's margin is proportional to its odds: `M_i = M·O_fair_i / n`. Inverting gives a closed form:

`O_fair_i = n·O_i / (n - M·O_i)`, i.e. `p_i = (n - M·O_i) / (n·O_i)`. It sums to exactly 1, because `sum p_i = S - M = 1`.
- It goes negative when `O_i > n/M`. Buchdahl notes the implied maximum offered price is n/M, e.g. 30 for a 3-way book with M = 10%.
- Evidence: yield of **+0.10%** on Pinnacle 1X2. Buchdahl calls it "a pretty good job" and it is the easiest method to compute.

### 7. Others seen (not needed for v1)
- Jensen-Shannon distance (in R `implied`).
- "Balanced book" (in R `implied`).
- Knowles-Woodland, Gandar, Goto conversion, and a domain-model "SysID" (Karimov et al. 2025, *Mathematics*). That paper claims its own method is best on 359k matches and 3.18M odds; this is the authors' own claim, and the per-method numbers appear only in figures.
- OO-EPC and FL-GLM (Goto et al. 2026) beat the classical methods for most books, but by tiny margins.
- FL-GLM-style methods need fitting on historical outcomes. That makes sense for us later (M2 calibration), and is close to the over-tax correction proposed in `consensus-and-over-tax.md`.

## Empirical comparisons (what the evidence actually says)

| Study | Data | Result | Strength |
|---|---|---|---|
| Buchdahl, *Wisdom of the Crowd* 2nd ed. | 136,876 Pinnacle 1X2 closes (410,628 odds), 2007-2016 | Yield to "fair" odds: equal margin -0.56%, WPO +0.10%, OR -0.20%, log/power +0.07%. Equal margin fails clearly; the other three are close. Time series: OR drifts negative; WPO and power drift slightly positive. | strong for soccer 1X2 |
| Goto, Takeishi, Yairi (arXiv 2604.17194, 2026) | 90,014 football matches, 5 books (football-data.co.uk), 2012-2024 | Mean log-loss, Pinnacle: mult 1.00449, num. Shin 1.00432, anal. Shin 1.00430, power 1.00431. Interwetten: 1.00575 / 1.00477 / 1.00479 / 1.00455. Multiplicative is worst at every book; power ≈ Shin. | strong for soccer 1X2; differences are small |
| Štrumbelj 2014 (IJF) | European football, several books | Shin beats basic normalisation (RPS) | medium (secondary citation only) |
| Karimov et al. 2025 (*Mathematics* 13(24):3976) | 359,035 matches | Their own domain method wins; Rascher-Shin MSE is 1.48x theirs | weak-medium (own-method claim) |
| Data Golf, "How sharp are bookmakers" | 106k golf matchups/3-balls, 11 books | Multiplicative de-vig of Pinnacle → expected ≈ realised ROI (e.g. >2% EV bin: 4.5% exp vs 3.7% real) | medium for 2-way/3-ball near even |

**Gaps:** we found no rigorous head-to-head comparison of methods on **US 2-way markets (NBA/NHL ML, spreads, totals) or on player props**. For props, the dominant error is side asymmetry (overs priced worse than unders at retail books, per the Upside vendor data). That is not a vig-split issue, so no symmetric de-vig method fixes it. **Action for M2:** collect Pinnacle closes plus results for NBA/NHL and score multiplicative/power/Shin by log-loss and by blind-bet yield (Buchdahl's test) on our own data. Expect differences of hundredths of a percentage point on sharp books.

## Favourite-longshot bias: how each method handles it

- Multiplicative: none. Longshots end up too short in fair terms, so they show up as false "value" (Buchdahl found 3,957 false value flags out of 111,909 odds).
- Additive: some; it removes the same absolute amount, which is relatively larger for longshots. It breaks (goes negative) at extremes.
- Power / Shin / WPO: strong, and the strength rises with the odds. Shin's FLB comes from the insider model. Power and WPO slightly **over**-correct in soccer according to Buchdahl.
- Odds ratio: moderate, and slightly **under**-corrects in soccer according to Buchdahl.
- The FLB in exchanges is lower than at bookmakers (Smith, Paton & Vaughan Williams 2006, *Economica*, UK horse racing). Kalshi shows a clear FLB of its own (Bürgi, Deng & Whelan, "Makers and Takers", 300k+ contracts; abstract only). So **exchange prices also need care at the extremes** (cheap contracts are overpriced).
- FLB strength drifts over time (Smith & Vaughan Williams 2010, IJF). If we fit FLB parameters, re-fit them periodically.

## Practical notes for `fair/`

- Use bisection or Brent with tolerance 1e-12 on the sum constraint, and cap at 200 iterations. All three root-found methods (power, Shin, OR) have a monotone objective in their single parameter, so bisection is safe.
- Reject inputs with `S <= 1` (arb or stale data): either flag them or fall back to multiplicative and add a warning.
- Two-sided markets only: we need **both sides from the same book at the same timestamp**. Never de-vig a pair assembled across books or times.
- Asian/alt lines and quarter lines: de-vig each line pair independently.
- Pinnacle American odds → decimal: `d = 1 + A/100` if A > 0, else `1 + 100/|A|`.

## Test vectors (computed by us with the formulas above; use in `tests/`)

- **2-way lopsided**, O = [1.30, 3.90] (S = 1.0256):
  - multiplicative: [0.7500, 0.2500]
  - additive = Shin: [0.75641, 0.24359], with Shin z = 0.025870 (closed form and root-finder agree)
  - power: k = 1.04762, [0.75968, 0.24032]
  - odds ratio: c = 1.0721, [0.7566, 0.2434]
  - WPO: [0.7564, 0.2436]
- **2-way near even**, O = [1.87, 1.95]:
  - multiplicative: [0.5105, 0.4895]
  - additive/Shin: [0.5110, 0.4890]
  - power: [0.5112, 0.4888]
  - odds ratio: [0.5110, 0.4890]
  - The largest disagreement is about 0.07 pp.
- **3-way**, Buchdahl's example O = [1.44, 4.42, 6.25] (built from fair odds 1.5/5/7.5 with M = 8% via WPO):
  - WPO recovers p = [0.6675, 0.1993, 0.1331], i.e. odds 1.498/5.016/7.513
  - odds ratio: c = 1.1702, [0.6601, 0.1999, 0.1400] (Buchdahl reports c = 1.17)
  - Shin: z = 0.04125, fair odds [1.513, 4.956, 7.292]
  - power: fair odds [1.492, 5.107, 7.468]

## Sources

- Buchdahl, J. *Using the Wisdom of the Crowd to Find Value in a Football Match Betting Market* (2nd ed.), football-data.co.uk: https://www.football-data.co.uk/The_Wisdom_of_the_Crowd_updated.pdf (opened; margin models and test pp. "Removing the Margin" to "Using 'True' Odds")
- Goto, K., Takeishi, N., Yairi, T. (2026). *Forecast Sports Outcomes under Efficient Market Hypothesis: Odds-Only and GLMs.* arXiv:2604.17194: https://arxiv.org/pdf/2604.17194 (opened; Table 1 log-loss)
- Egidi, L., Pauli, F., Torelli, N. (2018). *Combining historical data and bookmakers' odds in modelling football scores.* arXiv:1802.08848: https://arxiv.org/pdf/1802.08848 (opened; Shin formula eq. 2.2 and citation of Štrumbelj 2014)
- Karimov, A. et al. (2025). *Domain-Driven Identification of Football Probabilities.* Mathematics 13(24):3976: https://www.mdpi.com/2227-7390/13/24/3976 (opened; 2-way Shin closed form, method list)
- R package `implied` vignette (method definitions; additive = Shin for 2 outcomes): https://cran.r-project.org/web/packages/implied/vignettes/introduction.html
- Clarke, S., Kovalchik, S., Ingram, M. (2017). *Adjusting Bookmaker's Odds to Allow for Overround.* Am. J. Sports Science 5(6):45-49: https://www.sciencepublishinggroup.com/article/10.11648/j.ajss.20170506.12 (abstract via search only; the full text could not be fetched, 403)
- Data Golf, *How sharp are bookmakers?*: https://datagolf.com/how-sharp-are-bookmakers (opened; practitioner)
- Smith, M., Paton, D., Vaughan Williams, L. (2006). *Market Efficiency in Person-to-Person Betting.* Economica 73(292): https://ideas.repec.org/a/bla/econom/v73y2006i292p673-689.html (abstract)
- Smith, M., Vaughan Williams, L. (2010). *Forecasting horse race outcomes: new evidence on odds bias.* IJF 26(3): https://econpapers.repec.org/RePEc:eee:intfor:v:26:y::i:3:p:543-550 (abstract)
- Štrumbelj, E. (2014). *On determining probability forecasts from betting odds.* IJF 30(4):934-943. **Not opened**; cited via Egidi et al. above and the EAFIT note: https://www.eafit.edu.co/programas-academicos/pregrados/ingenieria-matematica/practicas-investigativas/Documents/sports-betting-odds.pdf (search snippet only)
- Bürgi, C., Deng, W., Whelan, K. *Makers and Takers: The Economics of the Kalshi Prediction Market* (CESifo WP): https://www.ifo.de/en/cesifo/publications/2025/working-paper/makers-and-takers-economics-kalshi-prediction-market (findings from abstract/search summary only; the PDF could not be fetched)
