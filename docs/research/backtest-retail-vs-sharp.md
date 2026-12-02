# Backtest: "bet the retail book when it beats sharp no-vig by ≥ X%" (soccer, 2021–2026)

**Question.** Does our core rule produce real edge when you take it to historical data, as measured by CLV against
the sharp close and checked against results? And does CLV actually predict realized ROI?

**Data and method** (`src/bk_lab/backtest/retail_vs_sharp.py`, reproduce with `uv run python scripts/backtest_retail.py`):
- football-data.co.uk, 6 leagues (E0, E1, D1, SP1, I1, F1) × seasons 2021/22–2025/26: about 10.5k matches.
- Pinnacle and five retail books (Bet365, William Hill, Bwin, Interwetten, BetVictor) are recorded at the same
  **pre-closing snapshot** (collected ~Fri/Tue before the round) and at the close. Markets: 1X2 and O/U 2.5.
- **Point-in-time decision**: fair = Pinnacle pre-close de-vigged (Shin for 3-way, power for 2-way, per
  `devig-calibration.md`); flag when `p_fair · d_retail − 1 ≥ X`.
- **Grading only**: CLV = `p_close · d_taken − 1` against the Pinnacle close (same devig); flat-$1 ROI from results.
  Clustered t is by match.
- **Caveats**:
  - Retail soccer books stand in for retail NBA.
  - Only two snapshots exist (no intraday), so the "decay" is pre-close → close.
  - Limits, voids and bet acceptance aren't modelled.
  - Several subsets were examined, so treat single cells at |t| ≈ 2 as noise unless they replicate.

## Results (generated 2026-12-02)

### By threshold
| subset | n | mean flagged edge | mean CLV | t (clustered) | beat close | flat ROI | t ROI |
|---|---|---|---|---|---|---|---|
| edge >= 0% | 2479 | +1.93% | +0.47% | 2.78 | 52.5% | -2.5% | -0.71 |
| edge >= 1% | 1269 | +3.37% | +1.09% | 3.81 | 55.2% | -4.0% | -0.73 |
| edge >= 2% | 726 | +4.82% | +1.35% | 3.56 | 55.6% | -6.3% | -0.79 |
| edge >= 3% | 458 | +6.22% | +2.11% | 3.39 | 57.2% | -11.7% | -1.15 |
| edge >= 5% | 206 | +9.13% | +3.82% | 3.46 | 59.2% | -29.0% | -2.03 |
| all retail prices (no filter) | 146763 | -6.38% | -6.38% | -213.00 | 18.4% | -7.0% | -18.28 |

### Edge >= 2% by odds band
| subset | n | mean flagged edge | mean CLV | t (clustered) | beat close | flat ROI | t ROI |
|---|---|---|---|---|---|---|---|
| odds (1, 2.0] | 53 | +3.01% | +3.92% | 4.19 | 81.1% | +18.8% | 1.77 |
| odds (2.0, 3.0] | 52 | +3.49% | +2.20% | 2.45 | 61.5% | -40.8% | -2.81 |
| odds (3.0, 5.0] | 212 | +4.34% | +1.11% | 2.71 | 59.9% | -0.2% | -0.02 |
| odds (5.0, 1000] | 409 | +5.47% | +1.03% | 1.79 | 49.4% | -8.3% | -0.66 |

### Edge >= 2% by market x book
| subset | n | mean flagged edge | mean CLV | t (clustered) | beat close | flat ROI | t ROI |
|---|---|---|---|---|---|---|---|
| 1x2 B365 | 186 | +3.85% | -0.38% | -0.44 | 55.9% | +35.9% | 1.80 |
| 1x2 WH | 107 | +4.56% | -1.17% | -0.77 | 50.5% | -34.6% | -1.85 |
| 1x2 BW | 84 | +3.87% | +0.64% | 0.35 | 56.0% | -19.5% | -1.23 |
| 1x2 IW | 104 | +4.10% | +3.63% | 3.16 | 67.3% | +3.3% | 0.20 |
| 1x2 VC | 214 | +5.89% | +2.46% | 1.90 | 47.7% | -26.6% | -1.83 |
| ou25 B365 | 31 | +8.99% | +7.04% | 4.05 | 87.1% | -17.9% | -0.66 |

### CLV bucket -> realized ROI (all retail prices, odds <= 3.0)
| CLV bucket | n | mean CLV | realized ROI | 95% CI |
|---|---|---|---|---|
| [-1.00, -0.08) | 21775 | -12.7% | -12.1% | ±1.4% |
| [-0.08, -0.04) | 17926 | -5.9% | -4.1% | ±1.5% |
| [-0.04, +0.00) | 17641 | -2.1% | -2.5% | ±1.4% |
| [+0.00, +0.03) | 8148 | +1.3% | +0.6% | ±2.1% |
| [+0.03, +1.00) | 7504 | +6.6% | +5.5% | ±2.4% |

## What this says (evidence labels per the project rules)

1. **CLV is the right metric. Strong evidence.** Across 73k retail prices at odds ≤3.0, realized ROI tracks mean CLV
   almost one-for-one in every bucket (CLV +6.6% → ROI +5.5% ±2.4%; CLV −12.7% → ROI −12.1% ±1.4%). That's direct
   support for the brief's choice of CLV vs a sharp close as the primary metric.
2. **The core rule has positive CLV, but most of the flagged edge decays. Medium evidence.** At ≥2%, flags averaged
   +4.8% at pre-close but kept **+1.35% CLV** at the close (t = 3.6; 55.6% beat the close, which just meets the
   brief's >55% bar). Roughly **28% of the flagged edge survives**. That's consistent with the brief's anecdote
   (a +2% edge gone within 30 min). Part of the decay is selection: we flag exactly where Pinnacle's pre-close is
   most likely to be wrong, so it regresses. Implication: **expect realized edge ≈ 1/3 of the flagged edge**, and
   set thresholds with that in mind.
3. **Longshots are a trap for both the rule and the metric. Medium evidence.** Higher thresholds mostly pick longer
   odds (mean 9.3 at ≥5%). CLV stays positive, but flat ROI turns negative (−29%, t = −2.0 at ≥5%). The
   favourite-longshot bias persists even in Pinnacle's close (see `devig-calibration.md`), so CLV against that close
   overstates longshot value. **Recommendation: cap scanner odds (e.g. ≤ +200 / decimal 3.0) or require a larger
   edge on longshots.**
4. **The rule works best on short prices.** At odds ≤2.0: CLV +3.9%, t = 4.2, 81% beat the close. But n = 53 over
   5 seasons × 6 leagues × 5 books, so it's rare. The 2.0–3.0 band's ROI of −41% (t = −2.8, n = 52) is most likely
   noise: its CLV is positive and it's one of many cells.
5. **Book matters.** Bet365 1X2 flags had *negative* CLV (−0.4%, n = 186): its deviations from Pinnacle were
   informative, not stale. Interwetten (+3.6%, t = 3.2) and BetVictor (+2.5%) were beatable. We don't know which kind
   retail is for NBA. That's exactly what live paper trades plus CLV will tell us (the edge_scan strategy in M3/M6).
6. **Volume reality.** About 726 flags at ≥2% across *five* books and 10.5k matches; one book gets only about 1/5 of
   that. Real edges are rare, which fits the brief's "the account is the scarce resource".

## Implications for the lab
- Keep CLV vs a sharp close as the headline metric (point 1).
- Scanner defaults: keep min_edge 2%, add an **odds cap / longshot penalty**, and report "expected realized edge
  ≈ flagged × 0.3" as an estimate until our own retail data replaces that factor.
- Judge retail specifically with live paper trades. Soccer retail evidence doesn't transfer automatically (point 5).
