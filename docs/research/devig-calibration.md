# Which vig-removal method is best calibrated? (M2 calibration check)

**Short answer.** On about 10.5k matches of Pinnacle soccer odds, all four longshot-weighted methods (additive, power,
Shin, odds-ratio) beat plain multiplicative normalisation in log loss, in every one of the five markets/snapshots
tested. The gap is small (2-4 x 10^-4 nats per match) and only borderline significant (t from -1.4 to -2.3, before any
multiple-comparison correction). The four alternatives can't be told apart (|t| <= 1.5 between them). The gap
between the **opening and closing** line is 6-14x larger and clearly significant (t = -2.7 for 1X2 and -4.3 for
O/U 2.5). That is solid evidence that the Pinnacle close is the sharper number.

**Recommended defaults** (estimates; soccer-only evidence):

| market type | default | runner-up | confidence |
|---|---|---|---|
| 3-way (1X2, any market with a draw or 3+ outcomes) | **shin** | power / additive (indistinguishable) | Low to moderate. Every alternative beats multiplicative in direction; only Shin clears \|t\| >= 2, at both snapshots (t = -2.01 close, -2.32 open), but the alternatives are within noise of each other. |
| 2-way (totals, spreads, moneylines) | **power** (the current `devig()` default) | additive = Shin (identical for 2 outcomes) | Low. Best point estimate everywhere, but t = -1.66 (close) / -1.42 (open) vs multiplicative. Not significant. |

Either way, **avoid multiplicative as the default** when longshots are involved. Its log-loss deficit is small, but it
leaves about 5% (relative) too much probability on prices of 5.0 and longer (see "practical size" below). On a
longshot that's a whole EV threshold's worth.

Reproduce: `uv run python scripts/calibrate_devig.py` (downloads 30 files once, then `--offline`). Raw output:
`data/results/devig_calibration.{json,md}`.

## Data

- Source: football-data.co.uk free CSVs (https://www.football-data.co.uk/data.php; column key
  https://www.football-data.co.uk/notes.txt), URL pattern `https://www.football-data.co.uk/mmz4281/<season>/<div>.csv`.
- Leagues: E0 (EPL), E1 (Championship), D1 (Bundesliga), SP1 (La Liga), I1 (Serie A), F1 (Ligue 1).
  Seasons 2021/22 to 2025/26. That's 30 files, each downloaded once and cached in `data/cache/football-data/`.
- Columns: `PSCH/PSCD/PSCA` (Pinnacle closing 1X2), `PSH/PSD/PSA` (Pinnacle "pre-closing" 1X2), `PC>2.5/PC<2.5`
  and `P>2.5/P<2.5` (closing and pre-closing O/U 2.5), `AHCh, PCAHH/PCAHA` (closing Asian handicap), `FTHG/FTAG/FTR`.
- **"Opening" is not the true open.** notes.txt: "Betting odds for weekend games are collected Friday afternoons, and on
  Tuesday afternoons for midweek games." So "opening" here means a snapshot taken roughly 1-3 days before kick-off.
- 11,668 matches parsed, none without a result. **Pinnacle odds stop on 2026-01-08**: in 2025/26 only 1,168 of 2,304
  matches have them, which accounts for nearly all the 1,135 matches missing closing 1X2 odds. Invalid odds were
  skipped and counted: booksum < 1 or price <= 1 in 1 closing 1X2, 6 closing O/U, 2 pre-closing O/U and 7 closing AH
  rows.
- Mean Pinnacle booksum: 1.0281 (1X2 close), 1.0320 (1X2 open), 1.0308 (O/U close), 1.0334 (O/U open), 1.0219 (AH
  close). These are low margins, which is one reason the method choice matters so little here.

## Method

For each market, every method de-vigs the prices (`bk_lab.fair.devig`). Each match is then scored with log loss
(-ln p of the realised outcome; the primary, proper score) and with the multi-class Brier score. Methods are compared
**paired, per match**: mean of (LL_method - LL_multiplicative), with standard error sd/sqrt(n) and t = mean/SE
(`bk_lab.fair.calibration.paired_comparison`). Negative means better than multiplicative. A "winner" needs |t| >= 2.
That bar is generous: 4 alternatives x 5 market sets = 20 tests, and the open/close sets reuse the same matches, so they
are not independent evidence.

## Results

### 1X2 closing (N = 10,532)

| method | log loss | Brier | LL diff vs mult (x1e-4) | SE (x1e-4) | t |
|---|---|---|---|---|---|
| additive | 0.98170 | 0.58525 | -2.82 | 1.60 | -1.77 |
| power | 0.98172 | 0.58526 | -2.60 | 1.67 | -1.56 |
| shin | 0.98174 | 0.58527 | -2.36 | 1.17 | **-2.01** |
| odds_ratio | 0.98180 | 0.58529 | -1.80 | 1.03 | -1.75 |
| multiplicative | 0.98198 | 0.58538 | 0 | | |

Between the alternatives: additive vs power t = -0.64, Shin vs power t = +0.42, Shin vs additive t = +1.09, odds-ratio
vs Shin t = +1.54. None of these differences is significant.

### 1X2 "opening" (pre-closing snapshot, N = 10,524)

| method | log loss | Brier | LL diff vs mult (x1e-4) | SE (x1e-4) | t |
|---|---|---|---|---|---|
| additive | 0.98357 | 0.58652 | -3.59 | 1.74 | **-2.07** |
| power | 0.98361 | 0.58653 | -3.15 | 1.85 | -1.70 |
| shin | 0.98363 | 0.58654 | -2.96 | 1.28 | **-2.32** |
| odds_ratio | 0.98371 | 0.58656 | -2.16 | 1.15 | -1.87 |
| multiplicative | 0.98393 | 0.58666 | 0 | | |

Best (additive) vs second (power): t = -1.19.

### O/U 2.5 closing (N = 10,465)

| method | log loss | Brier | LL diff vs mult (x1e-4) | SE (x1e-4) | t |
|---|---|---|---|---|---|
| power | 0.67199 | 0.47924 | -1.71 | 1.03 | -1.66 |
| odds_ratio | 0.67203 | 0.47928 | -1.30 | 0.71 | -1.83 |
| additive | 0.67203 | 0.47928 | -1.26 | 0.68 | -1.86 |
| shin | 0.67203 | 0.47928 | -1.26 | 0.68 | -1.86 |
| multiplicative | 0.67216 | 0.47940 | 0 | | |

Power vs odds-ratio: t = -1.27. Additive and Shin give identical numbers for 2-way markets: for two outcomes, Shin
reduces to the additive rule, and we observe the same values to 5 decimal places.

O/U 2.5 pre-closing (N = 10,447) gives the same ordering: power -1.47e-4 (t -1.42), odds-ratio -1.14e-4 (t -1.59),
additive/Shin -1.11e-4 (t -1.63).

### Asian handicap closing, half-goal lines only (N = 2,566)

All methods are tied (best: power, -0.06e-4, t -0.18). These markets sit near 50/50 (the line is set to balance them),
so the methods barely disagree. Integer and quarter lines (which can push or split) were excluded, leaving about 22%
of AH rows.

### Robustness by league and season (best method vs multiplicative, 1X2 close)

Additive vs multiplicative per league (x1e-4): SP1 -7.2 (t -1.73), E0 -5.2 (t -1.21), I1 -4.8 (t -1.26), F1 -2.8,
E1 +0.7, D1 +1.8. Per season: 2122 +3.5, 2223 -1.0, 2324 -7.4, 2425 -3.6, 2526 -8.8. The direction holds in 4 of 6
leagues and 4 of 5 seasons; no single split is decisive. For O/U the power advantage is concentrated in D1 (-10.3e-4,
t -2.78); the other leagues are near zero. So the 2-way result is fragile.

### Calibration table: additive (point-estimate best; Shin is within noise), 1X2 close, all 31,596 selections

| predicted bin | n | mean pred | observed | binomial SE | z |
|---|---|---|---|---|---|
| 0.0-0.1 | 1,057 | 0.0722 | 0.0624 | 0.0080 | -1.23 |
| 0.1-0.2 | 4,466 | 0.1581 | 0.1574 | 0.0055 | -0.13 |
| 0.2-0.3 | 11,736 | 0.2580 | 0.2582 | 0.0040 | +0.05 |
| 0.3-0.4 | 5,677 | 0.3391 | 0.3370 | 0.0063 | -0.33 |
| 0.4-0.5 | 3,520 | 0.4462 | 0.4480 | 0.0084 | +0.22 |
| 0.5-0.6 | 2,506 | 0.5479 | 0.5467 | 0.0099 | -0.12 |
| 0.6-0.7 | 1,432 | 0.6454 | 0.6529 | 0.0126 | +0.59 |
| 0.7-0.8 | 847 | 0.7431 | 0.7532 | 0.0150 | +0.68 |
| 0.8-0.9 | 331 | 0.8392 | 0.8429 | 0.0202 | +0.18 |
| 0.9-1.0 | 24 | 0.9157 | 0.8750 | 0.0567 | -0.72 |

The closing line, de-vigged, is well calibrated: no bin is off by more than 1.3 SE. By outcome type, mean fair
probabilities vs observed are home 0.4407 vs 0.4370, draw 0.2534 vs 0.2551, away 0.3060 vs 0.3079 (additive). The
multiplicative method gives home 0.4375, draw 0.2557 and away 0.3068, slightly closer on the home outcome. There is no
meaningful draw bias.

O/U 2.5 close (power): every bin is within 1.4 SE.

### Favourite-longshot pattern (1X2 close, per selection, bucketed by closing decimal odds)

| odds | n | raw 1/d | mult | additive | observed | z (obs vs mult) | flat-stake ROI at Pinnacle close | ROI SE |
|---|---|---|---|---|---|---|---|---|
| 1-1.3 | 607 | 0.8283 | 0.8014 | 0.8171 | 0.8122 | +0.67 | -2.0% | 1.9% |
| 1.3-1.6 | 1,722 | 0.6905 | 0.6703 | 0.6804 | 0.6887 | +1.63 | -0.3% | 1.6% |
| 1.6-2 | 3,031 | 0.5597 | 0.5442 | 0.5502 | 0.5497 | +0.61 | -1.8% | 1.6% |
| 2-2.5 | 3,601 | 0.4478 | 0.4362 | 0.4389 | 0.4493 | +1.59 | +0.5% | 1.9% |
| 2.5-3.5 | 8,868 | 0.3259 | 0.3175 | 0.3171 | 0.3125 | -1.02 | -4.1% | 1.5% |
| 3.5-5 | 8,840 | 0.2511 | 0.2443 | 0.2418 | 0.2429 | -0.32 | -3.6% | 1.8% |
| 5-8 | 3,476 | 0.1675 | 0.1627 | 0.1575 | 0.1568 | -0.94 | -7.0% | 3.7% |
| 8-12 | 975 | 0.1063 | 0.1030 | 0.0958 | 0.0841 | -1.94 | -21.5% | 8.4% |
| 12+ | 476 | 0.0642 | 0.0622 | 0.0534 | 0.0504 | -1.06 | -17.7% | 16.9% |

This is the classic favourite-longshot bias, visible even at Pinnacle's close. Favourites hit slightly more often than
multiplicative implies, and longshots less often. Flat-stake losses grow from about -1% on favourites to about -20% on
prices of 8+. Additive, power and Shin move probability off the longshots in the right direction, and the additive
column tracks the observed rate in most buckets. No single bucket is significant on its own (all |z| < 2). The pattern
is in the monotone trend, not in any one row.

For O/U 2.5 close the same pattern appears with two buckets that are mirror images: shorter sides at 1.6-2.0 hit 0.5549
vs 0.5425 implied (z +2.37), and longer sides at 2.0-2.5 hit 0.4283 vs 0.4437 (z -2.61). The flat ROI is -0.7% vs
-6.3%.

### Practical size: what the method choice does to a price

Mean |p_method - p_mult| per selection, 1X2 close: additive 0.36 pp, power 0.38 pp, Shin 0.27 pp (max 2.5-2.9 pp).
On selections priced 5.0 or longer (n = 4,927), the alternatives lower the fair probability by 0.44-0.61 pp on
average, which is **4-5% relative**. Since EV = p x d - 1, a 5% relative change in p is about 5 points of EV on a
longshot. Choosing multiplicative over power/Shin can turn a "+3% edge" on an 8.0 price into a negative-EV bet. Log
loss barely registers this, because longshots are rare and log loss averages over all matches. For EV decisions on
longshots and boosts, it matters.

### Opening vs closing (same matches, paired)

| market | method | N | LL open | LL close | close - open (x1e-4) | SE (x1e-4) | t |
|---|---|---|---|---|---|---|---|
| 1X2 | multiplicative | 10,519 | 0.98386 | 0.98205 | -18.1 | 6.7 | **-2.69** |
| 1X2 | additive | 10,519 | 0.98350 | 0.98177 | -17.3 | 7.0 | **-2.47** |
| O/U 2.5 | multiplicative | 10,441 | 0.67461 | 0.67220 | -24.1 | 5.6 | **-4.33** |
| O/U 2.5 | power | 10,441 | 0.67446 | 0.67203 | -24.3 | 5.9 | **-4.14** |

The close is better calibrated than a snapshot 1-3 days earlier by about 0.0018 nats (1X2) and 0.0024 nats (O/U) per
match. That is about 6x (1X2) and 14x (O/U) the size of the best de-vig method improvement. This supports using a sharp
no-vig **close** as the CLV benchmark (brief, "Success metrics"), and it says that *when* the fair line is taken
matters far more than *how* the vig is removed.

## How this compares with the literature

Štrumbelj (2014, International Journal of Forecasting, "On determining probability forecasts from betting odds",
https://doi.org/10.1016/j.ijforecast.2014.02.008) found Shin's method better than basic normalisation for 1X2 soccer
odds. Our data point the same way (Shin is the only method with |t| >= 2 at both snapshots), but with a smaller and less
certain margin. A likely reason is Pinnacle's low margin, which leaves the methods less to disagree about. Our numbers
are not a replication of that paper's setup. They are an independent check on 2021-2026 Pinnacle data.

## Caveats and open questions

- **Soccer-only evidence.** Nothing here was measured on NBA, NCAAB, NHL, Liiga or NBB. Applying these defaults there is
  an **estimate**: the favourite-longshot bias is widely reported across sports, so longshot-weighted methods are a
  reasonable prior, but this has not been tested. NBA/NHL moneylines and totals are 2-way, so the "power" default
  applies. The 2-way evidence is the weaker of the two.
- Pinnacle margins are low (2-3%). At the retail book margins (often 4.5-5% on 2-way markets, more on props) the methods
  diverge more and the choice matters more. These data can't say which method is right for de-vigging retail itself. For
  fair lines we de-vig the sharp book, not retail.
- Multiple testing: 20 method-vs-baseline tests at |t| >= 2 would produce about one false positive by chance. The
  consistent *direction* across all 5 market sets, 4 of 6 leagues and 4 of 5 seasons is the stronger evidence. The
  individual t-stats are not.
- Pinnacle's football-data feed ends on 2026-01-08. Re-running on later seasons needs another sharp source.
- Not tested: blended methods, per-league fitted margin weights, or Buchdahl-style "margin proportional to odds"
  (similar in spirit to power/odds-ratio). Possible M2 follow-up if the operator wants it.
