# Contributing to bk-lab

Thanks for wanting to help. This is a research tool. Please keep it that way.

## Rules for contributions

1. **Analysis only.** Do not add code that logs into a sportsbook, places or edits a bet, reads a session or cookie, or touches an account, slip, deposit, or withdrawal.
2. **No secrets.** Do not commit tokens, passwords, API keys, webhook URLs, personal config, bet logs, or database files. Copy `config/lab.example.toml` to `config/lab.toml` locally and keep `lab.toml` gitignored.
3. **No sportsbook-specific clients in this repo.** Endpoints, headers, market-id maps, and scraping for a named retail book belong in a private plugin (see `docs/plugins.md`). Public code should keep book identifiers generic (`retail`).
4. **Be polite to data sources.** Public unauthenticated endpoints only in the core repo. Respect rate limits and terms of use. Cache when you can; back off on 429.
5. **Test anything that computes money or probability.** Add or update tests in `tests/`.
6. **Label estimates.** Fair lines and edges are estimates. Do not claim an edge without a sample size and a confidence statement.

## How to work

```bash
uv sync
uv run pytest
uv run ruff check src tests
```

Open a pull request against `main` with a short description of what you changed and how you verified it. Small, focused PRs are easier to review.

If you want to discuss a new data source, a new league, or a paid API adapter, open an issue first.
