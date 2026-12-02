# Community and practitioner evidence: +EV, retail limits, boosts, CLV

Researched 2026-12-02.

## Access note (read first)
**We could not read Reddit directly.** `old.reddit.com/.../search.json` returned a 302 redirect to a login page. `www.reddit.com/...json` returned 403. The web-fetch tool refuses reddit.com, and the web-search tool rejects `reddit.com` as a domain filter ("not accessible to our user agent"). A third-party Reddit archive API was blocked by this session's permission policy, so we did not attempt it further. Searches without the domain filter returned almost no Reddit threads.

So this file does **not** summarise r/sportsbook, r/sportsbetting or r/algobetting threads first-hand. It uses the closest public substitutes: operator statements to regulators, news reporting, retail's own house rules, a Sportsbook Review forum thread (SBR is the older equivalent of r/sportsbook), and practitioner and vendor writing. Labels: **[official]** operator or regulator; **[news]**; **[forum anecdote]**; **[vendor]** sells tools or picks; **[data]** a stated sample. If the operator wants true Reddit coverage, someone with a logged-in browser would need to export threads. That is a operator decision, and the lab must not log in anywhere.

## TL;DR for the lab

1. **Retail books say outright that they limit odds-discrepancy betting.** A retail book spokesperson to CBS News (2026-10-26) said it limits "less than 0.15% of accounts", "generally in response to activity that appears designed to exploit errors or target discrepancies in odds", "irrespective of whether a customer is winning or losing". Our core method (bet when retail beats the Pinnacle no-vig price) is exactly that trigger. **Volume and pattern, not profit, is what the account risks.** [official, via news]
2. **retail's house rules also let it void bets** at odds "meaningfully different" from similarly situated US books, and at odds not updated after changed circumstances. Clearly labelled promotions are exempt from the odds-difference clause. **Boosts are the account-safe +EV channel. Stale-line snipes risk both a limit and a void.** [official]
3. **How fast:** there is no systematic data. The anecdotes run from "within hours" (secondhand: a Wyoming Gaming Commission report quoted in a newsletter, seen only in a search snippet and not verified) to "about three weeks, props first" (one affiliate blog). An SBR forum user said soft props got them limited quickly while the four major sports lasted much longer. Plan for **weeks, not months**, if we bet discrepancy-only at volume. [anecdote]
4. **What seems to trigger it (consensus across sources):** consistently beating the closing line or betting into discrepancies; mistake or stale lines; niche props and obscure markets; bonus abuse; arb patterns; odd precise stake sizes; quick withdrawals. Operators deny limiting for winning: Fanatics said "nearly half" of its limited customers were net losers when limited. [official + anecdote]
5. **Staying unlimited (the practices people use; none is proven):** mix in recreational action (parlays, SGPs, popular sides); bet round stakes well under market limits; avoid hammering the same soft prop type; take boosts and promos; withdraw infrequently; bet main markets and avoid exotic ones; do not bet every stale line. Consensus is that you can **delay** limits but not avoid them if you are genuinely +EV. [anecdote]
6. **Boost EV:** the method is uncontroversial. De-vig the unboosted sides against a sharp market, then compare the boosted price with the fair price. Action Network says it typically looks for at least 8% EV on boosts. The SGP correlation problem makes multi-leg boost pricing hard. [vendor]
7. **CLV practice:** the consensus is to measure against the **Pinnacle (or sharp) no-vig close**. The disagreement is over sample size (50 vs 100-500 vs thousands of bets). Our brief's ~300 bets per strategy with t ≥ 2 is a reasonable middle. Data Golf (golf) found realised ROI tracked Pinnacle-based expected ROI roughly 1:1. [data]
8. **Pitfalls everyone repeats:** trusting CLV on thin markets or on retail overs (see the props doc: about 33% "real"); small samples; grading voided or DNP bets as losses; ignoring limits and voids; parlay hold (state data: parlays hold well into double digits versus 4-6% for straights).

---

## 1. +EV betting against sharp no-vig lines

- The approach is the standard practitioner playbook and has academic support. Kaunitz, Zhong and Kreiner (arXiv 1710.02824) bet soccer where a book's odds exceeded the bookmaker consensus implied probability. Their numbers: 3.5% return on a 10-year closing-odds simulation; 5.5% over 3 months of paper trading; **8.5% over 265 real-money bets in 5 months**; **6.2% over 672 combined paper and real bets**. Then "bookmakers started to severely limit our accounts". Note that the brief's "672 real bets" mixes these together: only 265 were real money. https://arxiv.org/abs/1710.02824 [data]
- Data Golf (PGA matchups, 106k+ matchups collected since 2019): betting other books whenever Pinnacle's no-vig close implied an edge gave about +1.8% ROI on 3,435 bets at a 0% threshold and about +3.1-3.8% at 1-2% thresholds, with a "(roughly) 1 to 1 relationship" between expected and actual ROI. Their simulations show that luck still swings 1,000-bet results widely (5th-95th percentile -8.78% to +1.60% for random betting). https://datagolf.com/analyzing-betting-odds [data]
- Upside (vendor) shows sharp-reference choice matters by sport. For NHL game lines, the market moved toward Polymarket 64%, Kalshi 45%, FanDuel 28% and the retail book -19% of the time. For NBA: Polymarket 49%, FanDuel 44%, Kalshi 33%. https://upside.tools/research/beat-closing-line-still-losing [vendor data]
- **Disagreement:** whether Pinnacle alone is still sharp enough everywhere. Some writers argue its edge has eroded in some markets. We saw this only in search snippets and do not cite it as evidence. The lab should use a **weighted consensus** (Pinnacle plus exchanges) and record which source the close came from.

## 2. the retail book limiting: speed and triggers

What operators say [official / news]:
- the retail book to CBS News (article dated 2026-10-26): "applies customer-specific wagering limits to less than 0.15% of accounts as an enterprise risk control", "generally in response to activity that appears designed to exploit errors or target discrepancies in odds", "irrespective of whether a customer is winning or losing". Bettor anecdotes in the same piece: one pro was capped at $25 per bet on retail, and another was shown a $0.49 maximum on an NBA Cup wager. https://www.cbsnews.com/news/online-betting-apps-losers-perks-limiting-winners/
- At the Massachusetts Gaming Commission roundtable (Sept 2024), operators called it "stake factoring". BetMGM limits about 1% of MA patrons, citing "Specific wagering patterns, irregular behavior, bonus abuse". Fanatics said "nearly half" of its limited customers were net losers and over 90% of winners were never limited. retail's Jake List discussed limiting courtsiders, saying it limits "just what their behavior is". https://www.covers.com/industry/massachusetts-limiting-sports-betting-debate-sharps-roundtable-september-2024 and https://www.espn.com/sports-betting/story/_/id/41231266/espn-sports-betting-news-sportsbooks-defend-practice-limiting-sharp-customers
- Earlier, retail told the MGC that "less than 1%" of its users were limited (2024; reported in search snippets of Covers/SBD coverage).
- Massachusetts now requires books to notify a limited bettor within 48 hours with a specific reason (effective 2026-06-01). Early notices cited "wagering patterns" and "timing-based market concerns". https://www.sportsbookreview.com/news/massachusetts-makes-sportsbooks-justify-bettor-account-restrictions-june-5-2026/. If the operator's account is in a state without such a rule, he will get no notice.
- Kyle Kuzma (Kalshi investor) publicly accused retail of limiting "anyone who shows skill" and put retail parlay hold at about 25-40%. That is his claim, not data. https://www.covers.com/industry/kalshi-investor-kyle-kuzma-criticizes-draftkings-and-sportsbook-model-may-26-2026

Practitioner and forum reports [anecdote]:
- SBR thread "How to prolong account lifespan on soft books?" (April 2021): "The party doesn't last very long." Soft props got one user limited quickly while the "four major sports" lasted much longer. Payouts and support contacts may trigger manual reviews. "Try not to give anyone a reason to look at your account." Never bet mistake lines. https://www.sportsbookreview.com/forum/sportsbooks-industry/1946999-how-to-prolong-account-lifespan-on-soft-books
- An affiliate blog claims retail "tends to limit accounts within about three weeks, starting with prop bets under $10" (we saw this in a search snippet and did not open the page; treat as unverified): https://betsuite.ai/blog/how-to-avoid-getting-limited
- Prop-limit tightening in 2026 (unpublished internal sample): https://www.bettingonline.org/news/player-prop-limits-2026.html

**Consensus:** discrepancy betting, stale lines, soft props and arbs get you limited, and props go first. **Disagreement:** how fast (hours vs weeks), and whether "mug bets" help at all. One SBR poster doubted the fake square action is worth it.

## 3. Staying unlimited

Practices people recommend [anecdote]. Gathered from the SBR thread and from search-snippet summaries of practitioner guides (DeucesCracked, Tennessee V Substack, gambling911, OddsShopper), which we did not open:
- Round stakes ($5, $10, never $7.43). Our Kelly sizer should **round to whole dollars** and respect the $5 floor.
- Stay well below market limits, and bet main markets more than niche props.
- Mix in recreational bets (popular sides, small parlays, SGPs) and **take boosts and promos**. These are +EV or low-cost and look recreational.
- Do not bet every flagged edge. Ration discrepancy bets (e.g. at most N per day) and skip the most obviously stale lines.
- Withdraw infrequently and avoid support contacts about limits.
- Timing: some argue that betting close to start, when limits are higher and lines sharper, looks less sharp than betting openers. This is unverified.

**Lab implication:** treat the account as a scarce resource with a "heat budget". Log each bet's type (discrepancy / boost / recreational / model) and track the mix. The brief already says never snipe stale lines in bulk. Add a configurable daily cap on discrepancy bets.

## 4. Profit boosts: EV

- Method [vendor, consistent across sources]: remove the vig from the unboosted market (or better, use the sharp no-vig fair price), then EV = p_fair × d_boosted − 1. Action Network gives a worked parlay example (fair +327 against boosted +380 gives about 12.3% EV) and says it typically wants at least 8% EV. It warns that same-game correlation makes per-leg fair odds wrong for SGPs. We saw this via a search snippet; the page itself returned 403 to our fetcher. https://actionnetwork.com/education/how-to-calculate-which-odds-boosts-are-actually-worth-betting
- retail profit boost tokens apply only to net winnings and are single-use. Bonus bets pay profit only (stake not returned) and expire after 7 days (CBS promo pages, search snippet). The boost scanner must model the boost as `d_boost = 1 + (d−1)(1+b)`, subject to any max-winnings cap, as in the brief.
- Parlay hold context: a Deutsche Bank analyst estimate puts single-event hold at about 4-6% with parlays "well into double digits". State data cited in news put parlay hold around 17.7% (IL) and 18.7% (NJ) for 2025 YTD (search snippets of Covers/InGame). **An SGP boost has to overcome a large built-in hold.** This is why the brief puts SGP boosts last.

## 5. CLV tracking practice

- Benchmark: the **no-vig sharp close for the same market**. That means Pinnacle for main lines and the exchange close (Kalshi/Polymarket, volume-weighted) for props. [consensus]
- Sample size disagreement:
  - Buchdahl, as summarised secondhand: a consistent ~5% CLV edge might show significance in about 50 bets, versus thousands of bets for P&L. Search snippets only; the original Pinnacle article was not located.
  - Guides say 100-500 bets for CLV and 1,000+ for ROI (search snippets: betbank.ai, coresportsbetting).
  - Data Golf: chance can still produce 2-3% deviations in ROI even at 10k bets. https://datagolf.com/analyzing-betting-odds
  - **Lab rule (from brief):** report mean CLV, SE, t-stat and n per strategy. Aim for ≥300 bets and t ≥ 2. Treat P&L as secondary until 1,000+ bets.
- Upside's caution: CLV against a soft book's close (e.g. retail) overstates edge on overs. Its numbers: 95% real for unders but 33% for overs at the retail close. Exchange closes with little volume are unreliable. https://upside.tools/research/beat-closing-line-still-losing [vendor data]

## 6. Common pitfalls (cross-source)
1. Calling an edge from a few dozen results (variance; see Data Golf).
2. Measuring CLV against a soft close, or a thin exchange close.
3. Grading DNP props as losses: retail voids, Kalshi settles at fair. (sports-quant, props doc.)
4. Ignoring account cost: a +2% edge that burns the account in 3 weeks may be worth less than steady boosts.
5. Betting mistake lines that get voided under retail's "Error" rules: https://massgaming.com/wp-content/uploads/the retail book-House-Rules-8.18.25.pdf
6. Full Kelly on noisy edge estimates (see academic doc; Thorp; Baker & McHale).
7. SGPs and parlays without a correlation-aware price.

## Sources
- https://www.cbsnews.com/news/online-betting-apps-losers-perks-limiting-winners/
- https://www.covers.com/industry/massachusetts-limiting-sports-betting-debate-sharps-roundtable-september-2024
- https://www.espn.com/sports-betting/story/_/id/41231266/espn-sports-betting-news-sportsbooks-defend-practice-limiting-sharp-customers
- https://www.covers.com/industry/massachusetts-limiting-vip-programs-sports-betting-data-april-2025
- https://www.sportsbookreview.com/news/massachusetts-makes-sportsbooks-justify-bettor-account-restrictions-june-5-2026/
- https://www.covers.com/industry/kalshi-investor-kyle-kuzma-criticizes-draftkings-and-sportsbook-model-may-26-2026
- https://www.sportsbookreview.com/forum/sportsbooks-industry/1946999-how-to-prolong-account-lifespan-on-soft-books
- https://www.bettingonline.org/news/player-prop-limits-2026.html
- https://betsuite.ai/blog/how-to-avoid-getting-limited (search snippet only)
- https://actionnetwork.com/education/how-to-calculate-which-odds-boosts-are-actually-worth-betting (search snippet; 403 on fetch)
- https://massgaming.com/wp-content/uploads/the retail book-House-Rules-8.18.25.pdf
- https://arxiv.org/abs/1710.02824 (and PDF https://arxiv.org/pdf/1710.02824)
- https://datagolf.com/analyzing-betting-odds
- https://upside.tools/research/beat-closing-line-still-losing
- https://straighttothepoint.substack.com/p/the-weekender-surcharges-gg-wsop (context on MA limits debate, Aug 2024)
