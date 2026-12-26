# bk-lab

A sports-betting **research** lab: it estimates fair lines, scans a retail book for edges against a sharp or exchange close, measures closing-line value (CLV), and sizes suggested stakes. It produces **analysis only**.

This software never places, edits, or cashes out a bet. It never logs into a sportsbook, never touches a bet slip, session, cookie, or account, and it never deposits or withdraws money. Any sportsbook-specific client belongs in a private plugin (see [docs/plugins.md](docs/plugins.md)) and is not part of this repository.

## Responsible gambling

Betting involves risk. Never stake money you cannot afford to lose. If you or someone you know has a gambling problem, call **1-800-GAMBLER** or visit [https://www.ncpgambling.org](https://www.ncpgambling.org) for help.

## Setup

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/andrewhhong/bk-lab.git
cd bk-lab
uv sync
cp config/lab.example.toml config/lab.toml   # edit placeholders; do not commit this file
cp config/x_sources.example.toml config/x_sources.toml   # optional: your own curated X handle list
uv run pytest
uv run bk adapters                 # registered sources and leagues
uv run bk snapshot                 # fetch configured public sources -> data/bk.duckdb
uv run bk snapshot -s pinnacle -l nba
uv run bk events --league nba      # ESPN schedule/results (optional display odds)
uv run bk book-import              # file-drop or sample sportsbook board
uv run bk betlog import data/inbox/bets.csv
uv run bk stats
```

Layout: `src/bk_lab/{ingest,books,fair,scan,models,backtest,clv}`, example config in `config/lab.example.toml`, jobs in `scripts/`, research write-ups in `docs/research/`.

## Edge rules

The scanner does not treat every +2% price the same. Each pick is judged against an EV bar for its class, on the
weakest of the consensus, power and multiplicative de-vig EVs:

| pick | bar |
|---|---|
| near-even and favourite straights | +2.0% |
| prop Unders on a sharp fair | +1.5% |
| longshots above +120, and boosts | +3.25% |
| prop Overs and team-total Unders | +5.0% |

A pick that reaches the watch floor but fails a rule is paper-logged on the watchlist with the reason and is never
alerted. The other rules: a morning-through-afternoon window (05:00 to 16:00 ET, daylight-saving aware) that defers
2.0% to 3.25% straights to the evening, a 40-minute hold on props after injury news in that game, yes-only scorer
props paused, and model-fair picks right after injury news retired. A Kalshi-exact exchange-fair pilot is included
and off by default. Every threshold is a key in `config/lab.toml`; the details are in
[docs/status/2026-12-25-profitability-upgrades.md](docs/status/2026-12-25-profitability-upgrades.md).

These are research settings, not advice, and they do not make any pick a sure thing.

## Data sources and terms

Built-in ingest adapters call **public, unauthenticated** endpoints (Pinnacle guest API, Kalshi, Polymarket, ESPN, official NBA injury PDFs, football-data.co.uk). Please respect each provider's terms of use, rate limits, and robots rules. The HTTP client identifies itself and spaces requests; do not raise volume without checking the source's ToS.

- Cached third-party payloads (injury PDFs, exchange snapshots, scraped posts) are **not** redistributed in this repo. Fetch your own under the provider's terms.
- Official league injury reports and vendor odds feeds are typically not yours to republish. Test fixtures include the minimum needed to run the suite; do not treat them as a redistribution license.
- An optional X (Twitter) news study reads a curated handle list. Publishing or running that collector is subject to X's terms and a daily read budget; see `config/x_sources.toml` and `docs/research/x-news-signal.md`.

## Sportsbook plugins

The public tree ships a generic `SportsbookAdapter` (`fetch_board` → normalized rows), a file-drop inbox, and a sample adapter that reads bundled JSON. To connect a real retail book, keep endpoints, headers, and ID maps in a private plugin. See [docs/plugins.md](docs/plugins.md).

## License

MIT. See [LICENSE](LICENSE). Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).
