# Academic models: calibration, decorrelation, stale lines, ratings, Kelly

Researched 2026-12-02. For each paper we give the bibliographic data we verified (Crossref, arXiv or publisher), what it found, and what it means for bk-lab. Where we could not read the full text, we say so.

## TL;DR for the lab

1. **Calibrate first, then rank.** Walsh & Joshi (MLWA 2024; arXiv 2303.06021) report that picking NBA models by calibration beat picking by accuracy: average ROI +34.69% vs -35.17%. **A corrigendum exists** (doi:10.1016/j.mlwa.2025.100627, Feb 2025), but we could not open its text, and earlier arXiv versions reported very different ROIs (v1: 110.42% average). The brief quotes a corrected average ROI of -9.77%; **we could not verify that figure.** Treat the ROI numbers as unreliable and the methodological point (select by log loss or Brier, check reliability curves) as sound. Our models should be judged by calibration and CLV, never by accuracy.
2. **Decorrelate from the market.** Hubáček, Šourek & Železný (IJF 2019) trained NBA models to be accurate *and* less correlated with bookmaker odds, which gave positive cumulative profit on NBA 2007-2014. Hubáček & Šír extended this to "beating the market with a bad predictive model". Implication: a model that only reproduces the market adds nothing. Value comes from features the market under-weights (e.g. injury redistribution). Use the model as a filter on market-derived edges.
3. **Line movement is not perfectly efficient.** Simon (Management Science 2024) used opening-to-closing line paths from 4 books across 3,681 MLB games. Lines overreact (negatively autocorrelated changes), forecasts at weekend day-game start times are worse than 90 minutes earlier, and simple strategies would have profited. The paper is about MLB and overreaction, **not specifically stale lines on soft books.** This supports logging line paths and treating sharp moves as partly mean-reverting, and it is weak support for "bet the steam".
4. **Ratings models for thin leagues (Liiga, NBB, small NCAAB):** Elo-type ratings are a reasonable baseline but trail market odds where markets are liquid (Hvattum & Arntzen, IJF 2010, per secondary reviews). Dixon & Coles (1997) and Baio & Blangiardo (2010) give the Poisson and Bayesian hierarchical templates. Lopez, Matthews & Baumer's Bayesian state-space models (AoAS 2018) fit team strength from betting-market data across NBA, NHL, NFL and MLB. For thin leagues, start from a **market-anchored Bayesian rating** and only bet when model and retail disagree a lot, with small stakes.
5. **Kelly sizing:** full Kelly maximises log growth only if the edge is known. Thorp shows half Kelly keeps 3/4 of the growth rate while cutting the chance of ever losing half the bankroll from 1/2 to 1/8. Baker & McHale (Decision Analysis 2013) show Kelly should be **shrunk** under estimation error. Our 1/4 Kelly keeps about 44% of full-Kelly growth, and the chance of ever halving is about 1/128 under Thorp's continuous approximation, if the edge is real. The $5 floor will usually bind at these unit sizes, so in practice sizing is close to flat.
6. **NBA props/totals on arXiv:** no arXiv paper on NBA *player-prop* pricing was found. The closest are arXiv 2605.00864 (Polymarket NBA arbitrage: little single-market mispricing, liquidity-capped) and an unreviewed GitHub study (sports-quant) where the Kalshi NBA close beat every model. NBA totals look efficient except for an early-season over-bias found in older work.

---

## 1. Walsh & Joshi: calibration vs accuracy

- **Paper:** Conor Walsh, Alok Joshi, "Machine learning for sports betting: Should model selection be based on accuracy or calibration?" *Machine Learning with Applications* 16 (2024) 100539. doi:10.1016/j.mlwa.2024.100539. Preprint arXiv:2303.06021 (v1 2023-03-10 ... v4 2024-02-01). https://arxiv.org/abs/2303.06021 ; Bath portal https://researchportal.bath.ac.uk/en/publications/machine-learning-for-sports-betting-should-model-selection-be-bas/
- **Design:** models trained on several NBA seasons, with betting simulated on one season using published odds.
- **Reported results (v4 / journal abstract):** average ROI +34.69% (calibration-selected) vs -35.17% (accuracy-selected); best case +36.93% vs +5.56%.
- **Version instability:** arXiv v1 reported an average ROI of 110.42% (calibration) vs 2.98% (accuracy), with maxima of 902.01% and 222.84%. These came from search-result text of https://arxiv.org/html/2303.06021v1 and we did not open that page. Large swings between versions are a warning sign about the betting simulation, not about the calibration idea.
- **Corrigendum:** Crossref lists "Corrigendum to 'Machine learning for sports betting: should model selection be based on accuracy or calibration?' [MLWA Volume 16, June 2024, 100539]", doi:10.1016/j.mlwa.2025.100627, created 2025-02-08 (https://doi.org/10.1016/j.mlwa.2025.100627; ScienceDirect returned 403 to our fetcher, so the **content is unverified here**). The brief's "-9.77% average ROI" is plausibly from this corrigendum, but **we did not confirm it.** Action: someone with browser access should read the corrigendum and update this line.
- **Lab use:** the model-selection metric is log loss or Brier plus reliability diagrams (ECE). Report calibration on held-out data before any model's output enters `scan/`.

## 2. Hubáček et al.: decorrelating from the bookmaker

- **Paper:** Ondřej Hubáček, Gustav Šourek, Filip Železný, "Exploiting sports-betting market using machine learning," *International Journal of Forecasting* 35(2), 2019, 783-796. doi:10.1016/j.ijforecast.2019.01.001. Abstract at https://econpapers.repec.org/RePEc:eee:intfor:v:35:y:2019:i:2:p:783-796 ; author page https://ida.fel.cvut.cz/papers/hubacek2019exploiting.html. An erratum is listed for IJF 37(3) 2021 pp. 1304-1305 (per EconBiz snippet; contents not checked).
- **Idea:** besides accuracy, explicitly reduce the model's correlation with bookmaker-implied probabilities. It uses CNNs over player statistics and portfolio-theory bet allocation. Result (abstract): positive cumulative profits on NBA 2007-2014, "systematically", unlike the alternatives tested.
- **Follow-up:** Hubáček & Šír, "Beating the market with a bad predictive model," arXiv:2010.12508 (2020). It argues that profit is possible with a model *less* accurate than the market if it is decorrelated from it, and connects this to Kelly and portfolio optimisation. https://arxiv.org/abs/2010.12508. The arXiv abstract gives no numbers. A journal version (IJF 39(2) 2023, 691-719) appears in search results only.
- **Lab use:** when we build the NBA prop model, (a) include the market price as a feature or baseline and report the incremental log-loss gain over the market; (b) consider a decorrelation penalty; (c) use the model only to **veto or rank** market-derived edges (brief item 8).

## 3. Simon (2024): real-time line movement inefficiency

- **Paper:** Jay Simon, "Inefficient Forecasts at the Sportsbook: An Analysis of Real-Time Betting Line Movement," *Management Science* 70(12), 2024, 8583-8611. doi:10.1287/mnsc.2022.00456 (metadata and abstract via Crossref).
- **Data:** opening-to-closing line movement at four sportsbooks for 3,681 MLB games.
- **Findings (abstract):** forecasts are "mostly reliable", but "simple betting strategies ... would have yielded significant profit". Forecasts do not improve monotonically as start approaches: at weekend day-game start times they are significantly worse than 90 minutes earlier. Within-game sequences show suboptimal information use. Weak-form efficiency is rejected, with lines that "tend to overreact, exhibiting significant negatively autocorrelated changes".
- **Caveats:** MLB only; four books; strategies "for sophisticated bettors". This is not evidence that retail main lines in the NBA are stale relative to Pinnacle.
- **Lab use:** keep full line paths (our snapshots), test for negative autocorrelation in NBA and NHL, and avoid blindly chasing a move. A flagged edge that *came from* a fast overreaction may revert. Measure CLV at several horizons (T-90 min and close).

## 4. Elo and Bayesian models for thin leagues

- **Hvattum & Arntzen (2010)**, "Using ELO ratings for match result prediction in association football," *IJF* 26(3) 460-470, doi:10.1016/j.ijforecast.2009.10.002. The abstract (https://ideas.repec.org/a/eee/intfor/v26yi3p460-470.html) says Elo-derived covariates feed ordered-logit models, which are compared with six benchmark methods on economic and statistical measures. Secondary reviews (search snippets, unverified) summarise the result as: Elo beats other rating and econometric models, but market odds beat Elo.
- **Dixon & Coles (1997)**, "Modelling Association Football Scores and Inefficiencies in the Football Betting Market," *JRSS C* 46, doi:10.1111/1467-9876.00065. A time-weighted bivariate-Poisson-type model with a low-score correction. The abstract reports "a positive return when used as the basis of a betting strategy" on 1995-96 odds (an old, softer market).
- **Baio & Blangiardo (2010)**, "Bayesian hierarchical model for the prediction of football results," *J. Applied Statistics*, doi:10.1080/02664760802684177. A hierarchical Poisson with attack and defence effects shrunk toward league means, which suits small samples.
- **Lopez, Matthews & Baumer**, "How often does the best team win? A unified approach to understanding randomness in North American sport," arXiv:1701.05976 (later Annals of Applied Statistics 2018). Bayesian state-space models fit **from betting-market probabilities**, estimating team strength, within- and between-season variability and home advantage for the NBA, NHL, NFL and MLB. The NBA has the widest talent spread and the largest home edge, and the NHL and MLB are the most random. https://arxiv.org/abs/1701.05976
- **Lab design for Liiga / NBB / small NCAAB:**
  - Liiga: a Poisson or Dixon-Coles-style goals model on goals plus the liiga.fi `expectedHomeTeamGoals` (xG) fields, with time decay, a home effect and shrinkage. When any sharp price exists (Pinnacle often lists Liiga), anchor to it with a prior.
  - NBB: Elo or a Bayesian margin model on scores (lnb.com.br via nbb-api), with heavy shrinkage. Accept that the edge estimates are noisy and use the $5 floor only.
  - NHL's high randomness (Lopez et al.) means larger samples are needed for any claim.
  - Expect these to be **weak vs closing lines** (brief item 9). Their main job is to price markets where no sharp line exists.

## 5. Kelly criterion and fractional Kelly

- **Thorp**, "The Kelly Criterion in Blackjack, Sports Betting, and the Stock Market," *Handbook of Asset and Liability Management* (2008; reprinted in MacLean, Thorp & Ziemba eds., *The Kelly Capital Growth Investment Criterion*, 2011), doi:10.1016/B978-044453248-0.50015-0. PDF: https://www.gwern.net/doc/statistics/decision/2006-thorp.pdf. Key passages (§7.3, "The case for 'fractional Kelly'"):
  - "half Kelly" has a 3/4 growth rate but "much less chance of a big loss". Prob(doubling before halving) is 2/3 at full Kelly and 8/9 at half Kelly.
  - Eq. 7.13: P(ever falling to fraction x of the starting bankroll) = x^(2/c − 1) for Kelly fraction c. At c = 1, P(lose half) = 1/2. At c = 1/2 it is 1/8.
  - With an overestimated edge (true edge = half the estimate), full Kelly gives zero growth with "wild oscillations". Betting 1.5× Kelly then means ruin. "Overbetting is much more harmful than underbetting."
  - **Applied to our 1/4 Kelly (our arithmetic from Thorp's formulas, continuous-time approximation):** growth = c(2 − c) = 0.4375 of full-Kelly growth, and P(ever losing half) = 0.5^7 ≈ 0.8%, *if* the edge estimate is correct.
- **Baker & McHale (2013)**, "Optimal Betting Under Parameter Uncertainty: Improving the Kelly Criterion," *Decision Analysis* 10(3), doi:10.1287/deca.2013.0271. Abstract: Kelly "ignores uncertainty in the probability of winning", and bets "should be shrunk in the presence of this parameter uncertainty". Shrunken Kelly beat raw Kelly in simulation and on tennis data, and they give a "back of envelope" shrinkage correction.
- **Ziemba (2003)**, "Good and bad properties of the Kelly criterion," *Wilmott* (doi:10.1002/wilm.42820030205). Metadata only verified.
- **Lab implementation notes:** stake = clip(round(c × f* × bankroll_ref), $5 floor, cap), with f* = (p·d − 1)/(d − 1) and c = 0.25. Note that at $5-10 units the floor dominates. Consider making c depend on the uncertainty of the edge estimate (Baker & McHale), e.g. smaller c for props with a thin Kalshi reference. Tests are required (money math).

## 6. arXiv and related work on NBA props and totals

- **Cheng, Yang, Zou (2026)**, "Arbitrage Analysis in Polymarket NBA Markets," arXiv:2605.00864. 75M+ order-book snapshots, 173 games. Only 7 executable single-market in-game arbitrage episodes (median 3.6 s). 290 combinatorial episodes with a median return of 101 bp. 76.9% are capped at an average executable size of 14.8 shares. "Profound microstructural efficiency", but liquidity limits it to retail scale. https://arxiv.org/abs/2605.00864
- **sports-quant (GitHub, unreviewed):** NBA ensemble beat Elo by 0.016 log loss over 14,338 out-of-sample games, but was 0.016 *worse* than the Kalshi close on 1,556 games. The close encompasses every model. Bets placed 24 h out beat the close by about 1 point, which is less than Kalshi's taker fee. The props replication collapses once DNPs settle as the market does. https://github.com/RasmusCodes/sports-quant
- **Totals:** older literature finds NBA totals mostly efficient. There is an early-season over-bias (lines set too high early in the season), per Baryla, Borghesi, Dare & Dennis (Finance Research Letters 2007; abstract via search snippet): https://www.sciencedirect.com/science/article/abs/pii/S1544612307000177
- **Gap:** no peer-reviewed or arXiv study of **sportsbook NBA player-prop** efficiency was found. The best evidence is vendor data (upside.tools, see the props doc). The lab's own logged data could become the most relevant evidence we have.

## 7. Practical "measuring edge" anchors
- Kaunitz et al., arXiv 1710.02824: a consensus-implied-probability strategy returned 6.2% over 672 bets (407 paper + 265 real), and the authors were then limited. https://arxiv.org/abs/1710.02824
- Data Golf: expected vs realised ROI roughly 1:1 when betting against Pinnacle's no-vig close. https://datagolf.com/analyzing-betting-odds

## Sources
- https://arxiv.org/abs/2303.06021
- https://researchportal.bath.ac.uk/en/publications/machine-learning-for-sports-betting-should-model-selection-be-bas/
- https://doi.org/10.1016/j.mlwa.2024.100539
- https://doi.org/10.1016/j.mlwa.2025.100627 (corrigendum; content not accessible to us)
- https://api.crossref.org/works/10.1016/j.mlwa.2025.100627
- https://econpapers.repec.org/RePEc:eee:intfor:v:35:y:2019:i:2:p:783-796
- https://ida.fel.cvut.cz/papers/hubacek2019exploiting.html
- https://arxiv.org/abs/2010.12508
- https://doi.org/10.1287/mnsc.2022.00456 (abstract via https://api.crossref.org/works/10.1287/mnsc.2022.00456)
- https://ideas.repec.org/a/eee/intfor/v26yi3p460-470.html
- https://doi.org/10.1111/1467-9876.00065
- https://doi.org/10.1080/02664760802684177
- https://arxiv.org/abs/1701.05976
- https://www.gwern.net/doc/statistics/decision/2006-thorp.pdf
- https://doi.org/10.1287/deca.2013.0271
- https://doi.org/10.1002/wilm.42820030205
- https://arxiv.org/abs/2605.00864
- https://github.com/RasmusCodes/sports-quant
- https://www.sciencedirect.com/science/article/abs/pii/S1544612307000177
- https://arxiv.org/abs/1710.02824
- https://datagolf.com/analyzing-betting-odds
