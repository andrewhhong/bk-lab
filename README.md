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

## Data sources and terms

Built-in ingest adapters call **public, unauthenticated** endpoints (Pinnacle guest API, Kalshi, Polymarket, ESPN, official NBA injury PDFs, football-data.co.uk). Please respect each provider's terms of use, rate limits, and robots rules. The HTTP client identifies itself and spaces requests; do not raise volume without checking the source's ToS.

- Cached third-party payloads (injury PDFs, exchange snapshots, scraped posts) are **not** redistributed in this repo. Fetch your own under the provider's terms.
- Official league injury reports and vendor odds feeds are typically not yours to republish. Test fixtures include the minimum needed to run the suite; do not treat them as a redistribution license.
- An optional X (Twitter) news study reads a curated handle list. Publishing or running that collector is subject to X's terms and a daily read budget; see `config/x_sources.toml` and `docs/research/x-news-signal.md`.

## Sportsbook plugins

The public tree ships a generic `SportsbookAdapter` (`fetch_board` → normalized rows), a file-drop inbox, and a sample adapter that reads bundled JSON. To connect a real retail book, keep endpoints, headers, and ID maps in a private plugin. See [docs/plugins.md](docs/plugins.md).

## License

MIT. See [LICENSE](LICENSE). Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).
