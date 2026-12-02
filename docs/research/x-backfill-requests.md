# X backfill requests: historical posts for the X news backtest

Generated 2026-12-02 by `bk x-candidates --top 20` (regenerate any time; responses are cached).

**How these were chosen.** From this season's box scores (2026-10-20 → 12-01) I took every news event for a regular
(≥28 mpg, ≥5 games): the first game of an absence streak (*out*, 125 events) and the first game back after ≥2 missed
(*return*, 31). Each was ranked by the size of its pre-game **Kalshi game-market move** for that team, from 5 p.m.
ET the day before (*out*) or 10 a.m. game day (*return*) to tip, using hourly candles. Below are the 20 games with the
biggest moves.
- The move is the market's whole pre-game move, so it can include other news (e.g. the opponent's star out).
  That's why each game lists every news player on both sides, with one query per team.
- These are the events where X news had the most to say before the line settled.

**What I need per query** (26 queries, likely 1–2 reads each, ≈ 26–52 of the ~570 reads/day left after the live
plan):
- Run each query as a **full-archive search** (`search_posts_all`) with the row's exact `start_time`/`end_time`
  (UTC): from **5 p.m. ET the day before to 15 min after tip**. This replaces the `since:`/`until:` dates in the
  first version.
- Format: the usual JSONL (`id` = status ID, `author`, `created_at`, `text`, `url`, plus `seen_at` if relevant;
  for historical reads `seen_at` can be omitted).
- Location: `data/x_inbox/backfill/`.
- The queries use `from:` handles plus the player's last name and `-is:retweet`. There's no keyword clause like
  "out", because simple out/injury clauses miss words like "sidelined"; status parsing happens on our side.
- Replies are included on purpose: beat writers often break news in replies, and the name filter keeps volume
  small. If a query is noisy, add `-is:reply` and note it in the drop.
- If a query hits 25 posts (a full page), please page once more.
- If a handle turns out wrong when you verify, swap in the corrected one; the query is just `from:` terms.

Then `bk x-backtest` measures, per post:
- lead vs the **archived official injury PDFs** (15-min reports)
- the **Kalshi 1-minute reaction** on the game market and on the points ladder closest to 50% for the player and
  top teammates

**Search operators used:** `from:`, `OR`, quoted names, `-is:retweet`, with time bounds via the API's
`start_time`/`end_time`. Handles reflect the operator's 2026-12-02 verification. MIL uses @fmaddenNBA (secondary)
because Owczarski's X account is inactive.

| # | game date | tip (ET) | Kalshi pre-game move | team | news players | start_time (UTC) | end_time (UTC) | query |
|---|---|---|---|---|---|---|---|---|
| 1 | 2026-11-14 | 19:30 | CLE 0.58->0.24 (-33.5c) | CLE | Donovan Mitchell (out, 25.2 ppg); James Harden (out, 19.1 ppg) | 2026-11-13T22:00:00Z | 2026-11-15T00:45:00Z | `("Harden" OR "Mitchell") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:ChrisFedor OR from:cavs) -is:retweet` |
| 2 | 2026-11-18 | 19:00 | PHI 0.59->0.35 (-23.5c) | PHI | Jaylen Brown (out, 21.4 ppg); Tyrese Maxey (out, 25.1 ppg) | 2026-11-17T22:00:00Z | 2026-11-19T00:15:00Z | `("Brown" OR "Maxey") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:PompeyOnSixers OR from:sixers) -is:retweet` |
| 3 | 2026-11-21 | 19:30 | NYK 0.67->0.47 (-19.0c) | NYK | Karl-Anthony Towns (out, 21.5 ppg); OG Anunoby (out, 15.9 ppg) | 2026-11-20T22:00:00Z | 2026-11-22T00:45:00Z | `("Anunoby" OR "Towns") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:FredKatz OR from:nyknicks) -is:retweet` |
| | | | | POR | Deni Avdija (return, 23.7 ppg) | 2026-11-20T22:00:00Z | 2026-11-22T00:45:00Z | `("Avdija") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:jwquick OR from:trailblazers) -is:retweet` |
| 4 | 2026-11-08 | 18:00 | LAL 0.47->0.29 (-18.0c) | LAL | Luka Doncic (out, 35.8 ppg) | 2026-11-07T22:00:00Z | 2026-11-08T23:15:00Z | `("Doncic") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:DanWoikeSports OR from:Lakers) -is:retweet` |
| 5 | 2026-11-23 | 22:00 | SAS 0.86->0.71 (-15.0c) | SAS | Victor Wembanyama (out, 30.9 ppg); De'Aaron Fox (out, 12.1 ppg) | 2026-11-22T22:00:00Z | 2026-11-24T03:15:00Z | `("Fox" OR "Wembanyama") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:JMcDonald_SAEN OR from:spurs) -is:retweet` |
| 6 | 2026-10-24 | 22:00 | GSW 0.36->0.23 (-13.5c) | GSW | Brandin Podziemski (out, 16.5 ppg) | 2026-10-23T21:00:00Z | 2026-10-25T02:15:00Z | `("Podziemski") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:anthonyVslater OR from:warriors) -is:retweet` |
| 7 | 2026-11-09 | 19:00 | LAL 0.57->0.45 (-13.0c) | LAL | Quentin Grimes (out, 11.6 ppg); Austin Reaves (out, 24.1 ppg) | 2026-11-08T22:00:00Z | 2026-11-10T00:15:00Z | `("Grimes" OR "Reaves") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:DanWoikeSports OR from:Lakers) -is:retweet` |
| 8 | 2026-10-28 | 22:30 | LAL 0.62->0.49 (-13.0c) | LAC | Rui Hachimura (out, 14.7 ppg) | 2026-10-27T21:00:00Z | 2026-10-29T02:45:00Z | `("Hachimura") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:LawMurrayTheNU OR from:LAClippers) -is:retweet` |
| | | | | LAL | Luka Doncic (out, 35.8 ppg) | 2026-10-27T21:00:00Z | 2026-10-29T02:45:00Z | `("Doncic") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:DanWoikeSports OR from:Lakers) -is:retweet` |
| 9 | 2026-11-02 | 19:30 | IND 0.35->0.23 (-13.0c) | ATL | Jalen Johnson (out, 20.4 ppg) | 2026-11-01T22:00:00Z | 2026-11-03T00:45:00Z | `("Johnson") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:WilliamsLaurenL OR from:ATLHawks) -is:retweet` |
| | | | | IND | Andrew Nembhard (out, 14.9 ppg); Pascal Siakam (out, 22.6 ppg) | 2026-11-01T22:00:00Z | 2026-11-03T00:45:00Z | `("Nembhard" OR "Siakam") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:ScottAgness OR from:Pacers) -is:retweet` |
| 10 | 2026-11-11 | 22:00 | OKC 0.56->0.42 (-13.0c) | OKC | Ajay Mitchell (out, 17.5 ppg) | 2026-11-10T22:00:00Z | 2026-11-12T03:15:00Z | `("Mitchell") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:Justintohoops OR from:okcthunder) -is:retweet` |
| 11 | 2026-10-28 | 19:00 | IND 0.42->0.29 (-12.5c) | IND | Tyrese Haliburton (out, 19.8 ppg) | 2026-10-27T21:00:00Z | 2026-10-28T23:15:00Z | `("Haliburton") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:ScottAgness OR from:Pacers) -is:retweet` |
| 12 | 2026-11-22 | 18:00 | MIA 0.50->0.62 (+12.5c) | MIA | Giannis Antetokounmpo (out, 28.4 ppg) | 2026-11-21T22:00:00Z | 2026-11-22T23:15:00Z | `("Antetokounmpo") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:eric_nehm OR from:MiamiHEAT) -is:retweet` |
| | | | | OKC | Shai Gilgeous-Alexander (out, 31.9 ppg) | 2026-11-21T22:00:00Z | 2026-11-22T23:15:00Z | `("Gilgeous-Alexander") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:Justintohoops OR from:okcthunder) -is:retweet` |
| 13 | 2026-11-30 | 19:00 | DEN 0.48->0.36 (-11.5c) | DEN | Jamal Murray (out, 25.9 ppg); Aaron Gordon (out, 11.3 ppg); Christian Braun (out, 14.0 ppg) | 2026-11-29T22:00:00Z | 2026-12-01T00:15:00Z | `("Braun" OR "Gordon" OR "Murray") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:BennettDurando OR from:nuggets) -is:retweet` |
| | | | | DET | Duncan Robinson (return, 16.5 ppg) | 2026-11-29T22:00:00Z | 2026-12-01T00:15:00Z | `("Robinson") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:omarisankofa OR from:DetroitPistons) -is:retweet` |
| 14 | 2026-10-30 | 19:30 | PHI 0.53->0.41 (-11.0c) | PHI | Jaylen Brown (out, 21.4 ppg) | 2026-10-29T21:00:00Z | 2026-10-30T23:45:00Z | `("Brown") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:PompeyOnSixers OR from:sixers) -is:retweet` |
| 15 | 2026-11-28 | 20:00 | CHI 0.55->0.44 (-11.0c) | CHI | Josh Giddey (out, 10.2 ppg) | 2026-11-27T22:00:00Z | 2026-11-29T01:15:00Z | `("Giddey") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:KCJHoop OR from:chicagobulls) -is:retweet` |
| 16 | 2026-11-06 | 20:00 | TOR 0.69->0.58 (-10.5c) | TOR | Immanuel Quickley (out, 17.7 ppg); Scottie Barnes (out, 27.5 ppg) | 2026-11-05T22:00:00Z | 2026-11-07T01:15:00Z | `("Barnes" OR "Quickley") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:BlakeMurphyODC OR from:Raptors) -is:retweet` |
| 17 | 2026-11-24 | 19:00 | DET 0.54->0.43 (-10.5c) | DET | Cade Cunningham (out, 24.2 ppg) | 2026-11-23T22:00:00Z | 2026-11-25T00:15:00Z | `("Cunningham") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:omarisankofa OR from:DetroitPistons) -is:retweet` |
| 18 | 2026-11-23 | 19:00 | PHI 0.59->0.49 (-9.5c) | PHI | Joel Embiid (out, 19.6 ppg); Jaylen Brown (return, 21.4 ppg) | 2026-11-22T22:00:00Z | 2026-11-24T00:15:00Z | `("Brown" OR "Embiid") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:PompeyOnSixers OR from:sixers) -is:retweet` |
| 19 | 2026-11-13 | 20:00 | CLE 0.53->0.43 (-9.5c) | CLE | Evan Mobley (out, 16.9 ppg) | 2026-11-12T22:00:00Z | 2026-11-14T01:15:00Z | `("Mobley") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:ChrisFedor OR from:cavs) -is:retweet` |
| | | | | MIA | Pelle Larsson (out, 11.4 ppg) | 2026-11-12T22:00:00Z | 2026-11-14T01:15:00Z | `("Larsson") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:eric_nehm OR from:MiamiHEAT) -is:retweet` |
| 20 | 2026-11-30 | 20:00 | SAS 0.84->0.76 (-9.0c) | SAS | Victor Wembanyama (out, 30.9 ppg); Dylan Harper (out, 18.3 ppg) | 2026-11-29T22:00:00Z | 2026-12-01T01:15:00Z | `("Harper" OR "Wembanyama") (from:ShamsCharania OR from:WindhorstESPN OR from:JakeLFischer OR from:TheSteinLine OR from:ChrisBHaynes OR from:JMcDonald_SAEN OR from:spurs) -is:retweet` |
