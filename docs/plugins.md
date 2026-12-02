# Sportsbook plugins

Core lab code never talks to a named retail sportsbook. It consumes **normalized rows** (`PriceRow` / `OddsRow` in `src/bk_lab/ingest/base.py`) that already have a generic `book` id (the public default is `"retail"`).

## Interface

A plugin is a class that implements `bk_lab.books.base.SportsbookAdapter`:

```python
class MyBook:
    name = "my_book"     # the [books.<name>] key in config/lab.toml
    book = "retail"      # value written to odds_snapshots.book; keep this generic
    def fetch_board(self, leagues: list[str] | None = None) -> list[OddsRow]:
        ...
```

`fetch_board` should return the current board (main lines, alternates, team totals, player props) already mapped onto the lab's market/period/selection vocabulary. It must not log in, use cookies or credentials, or touch a bet slip or account.

## How to load one

In your local `config/lab.toml` (not committed):

```toml
[books.my_book]
adapter = "private.my_module:MyBookAdapter"  # or an installed entry point name
book = "retail"
# any other constructor kwargs go here
```

Drop `private/my_module.py` next to the repo (the `private/` directory is gitignored except for a README). You can also ship a separate private package and register it under the `bk_lab.sportsbooks` entry-point group.

Built-in adapters (safe to keep public):

| Name          | What it does                                              |
|---------------|-----------------------------------------------------------|
| `file_inbox`  | Reads CSV/JSON/JSONL you drop in `data/inbox/retail/` (format: [book-inbox.md](book-inbox.md)) |
| `sample`      | Serves `fixtures/sample_board.json` (no network)          |

Enable the sample adapter with `enabled = true` under `[books.sample]` and run `uv run bk book-import`.

## ESPN display odds

The ESPN adapter still fetches schedule and scores from ESPN's public API. Display odds are ingested only for provider names listed in `retail.espn_provider_map`. The public default maps the bundled fixture name `ExampleBook` → `retail`. Add any other provider names only in your local config.

## What belongs in the plugin, not here

- Named-book API or web endpoints, headers, cookies, or app tokens
- Event and market ID mappings for a specific book
- Field names or feed contracts that identify a specific operator

The scanner looks at `scan.target_books` (default `["retail"]`). Some reports (the feed's line-movement drill-down, the
injury repricing log, the replay backtest) still assume the target book id is `retail`, so have your plugin write
`book = "retail"` unless you have checked those paths for your own id.
