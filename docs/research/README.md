# bk-lab research index

Each file has a TL;DR, evidence labels (strong / medium / weak; vendor sources marked) and real URLs. Status: 2026-12-02.

| File | Headline finding | Evidence |
|---|---|---|
| [vig-removal.md](vig-removal.md) | Don't use multiplicative. Use power for 2-way and Shin/power for 3-way. The method matters far less than the price source (Pinnacle log-loss differences ~2e-4). | strong (literature) |
| [devig-calibration.md](devig-calibration.md) | Our own test, 10.5k Pinnacle soccer matches: longshot-weighted methods beat multiplicative in all 5 market sets (small, borderline, t ≈ −1.7 to −2.3). Close vs pre-close matters 6–14× more. | medium (soccer only) |
| [clv-and-sharp-close.md](clv-and-sharp-close.md) | CLV = p_close·d − 1. Use an event-clustered t; n ≈ (2·sd/mean)²; 300 bets detects ~1% CLV. **Kaunitz et al.'s +6.2% was p = 0.089 over 407 paper + 265 real bets.** Exchange closes are valid only if liquid. | strong / medium |
| [backtest-retail-vs-sharp.md](backtest-retail-vs-sharp.md) | Our backtest: **CLV predicts realized ROI ~1:1** (73k prices). The "≥2% over Pinnacle" rule keeps +1.35% CLV (t = 3.6), but only ~28% of the flagged edge survives to the close. Longshots are a trap. Some books aren't beatable. | strong (CLV→ROI), medium (rule) |
| [consensus-and-over-tax.md](consensus-and-over-tax.md) | Log-odds pool: Pinnacle 1.0, exchanges by volume, retail 0. Prop over tax as a logit shift; Upside prior NBA 1.7 pp (vendor). ~5k graded props per cell needed to estimate it ourselves. | medium / weak (vendor) |
| [props-and-injury-latency.md](props-and-injury-latency.md) | Injury PDF URL pattern every 15 min (ET). No rigorous public study of prop repricing speed, so we must measure it. **Grade DNPs as void**, or a fake edge appears. | medium; latency unknown |
| [community-reddit.md](community-reddit.md) | Reddit was blocked to our fetchers (not worked around), so this uses secondary sources. retail says it limits activity that "target[s] discrepancies in odds"; its house rules allow voiding stale-odds bets; labelled promos are exempt, so **boosts are the account-safe channel**. | medium (operator statements), weak (anecdote) |
| [free-data-sources.md](free-data-sources.md) | Endpoints and limits: Kalshi (self-cap ~2 req/s), Polymarket Gamma/CLOB (published limits), ESPN (incl. retail display lines), football-data columns, Liiga API. Pinnacle's official API has been closed since 2025-07; the guest API is fragile. | live-checked |
| [x-news-signal.md](x-news-signal.md) (+ [evidence](x-news-evidence.md)) | X injury/lineup news vs retail repricing: study design, ranked handles, read budget. No NBA latency study exists; on Betfair soccer, salient news was priced in ~10 s and softer information lingered 60 s or more. Post-vs-official-report and post-vs-exchange can be backtested; retail lag is forward-only. | medium (soccer), unverified (NBA affiliate claims) |
| [academic-models.md](academic-models.md) | ML only as a calibrated filter (Walsh & Joshi; the −9.77% corrigendum figure is unverified). Decorrelate from the book (Hubáček). Simon 2024 is about MLB overreaction, **not** stale lines. 1/4 Kelly keeps ~44% of growth with much lower drawdown risk. | medium |

## Corrections to the brief found by research
- Kaunitz et al.: 672 bets were 407 paper + 265 real, and the +6.2% is not significant at 5% (p = 0.089).
- Simon 2024 (Mgmt Sci) studies MLB line overreaction, not stale lines on soft books.
- Walsh & Joshi's corrigendum exists, but the −9.77% figure couldn't be verified.

## Gaps
- No first-hand Reddit threads (blocked). Real coverage would need a logged-in browser, which is the operator's call.
- No rigorous devig comparison for US 2-way markets or props; ours will come from accumulated closes.
- Prop repricing latency at retail: no public evidence, so `repricing_latency` will measure it.
