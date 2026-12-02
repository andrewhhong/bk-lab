# Sportsbook board inbox (file drop)

The scanner compares sportsbook prices with the no-vig sharp/exchange fair line. Boards come from **book adapters**
(`src/bk_lab/books/`), configured in `config/lab.toml`:

```toml
[books.retail_inbox]
adapter = "file_inbox"     # built-in generic adapter; or "module.path:ClassName" for a plugin (see private/README.md)
book = "retail"        # written to odds_snapshots.book
inbox = "data/inbox/retail"
source = "file_inbox"
```

Interface: `SportsbookAdapter` in `src/bk_lab/books/base.py` (`name`, `book`, `fetch_board(leagues) -> [OddsRow]`).
OddsRow is the normalized row every ingest adapter writes, so a scraper, a paid odds API or a file drop all plug
in the same way. Core code never imports a book-specific module; `books/loader.py` loads adapters by config name.

## Staleness and coverage log
A file is **stale** when its newest price (the latest `ts` in it, or the file's modified time if no row has a `ts`)
is older than `scan.max_book_age_min` (20 min) when the lab reads it. Stale files are not imported; they move to
`stale/`. Fresh files move to `processed/`.

Every run appends one line per book to `data/logs/book_inbox.jsonl`: per file, `status` (imported / stale /
unreadable), `age_min`, `rows`, `errors`, `sources`, `events`, and rows by league and market group
(`main`, `alts`, `team_totals`, `props`). The scan then logs, in `data/logs/snapshot.log`, how many fresh retail prices
matched a sharp/exchange fair price, by league and group, e.g.
`scan: 1 edges, 0 watch; retail prices matched/fresh 158/432 [nba:main=70/70 ncaab:main=70/344 nhl:main=18/18]`.

The snapshot job runs `bk scan --scheduled` after every snapshot (10 min), so a drop is picked up within 10 minutes.
To use it sooner, run `bk scan` yourself.

## File drop format
Drop `.csv`, `.json` (a list, or `{"rows": [...]}`) or `.jsonl` files into the inbox. `bk scan` (and `bk book-import`)
reads them, writes the rows, and moves each file to `processed/`. Bad records are reported and skipped; a file that
can't be parsed stays in place.

| column | aliases | required | values |
|---|---|---|---|
| `league` | | yes | `nba`, `ncaab`, `nhl`, `liiga`, `nbb`, `epl`, `ucl`, … |
| `event` | `game` | yes* | `"AWAY @ HOME"` (team names or codes). *Or give `away` and `home` columns. |
| `market` | `type` | yes | `moneyline`/`ml`, `spread`, `total`, `team_total`, `alt_spread`, `alt_total`, `alt_team_total`, props: `points`, `rebounds`, `assists`, `threes`/`3pm`, `pra`, `pts_reb`, `pts_ast`, `reb_ast`, `steals`, `blocks`, `turnovers`, `goals`, `shots_on_goal`/`sog`, `saves`, or any `player_<stat>` |
| `selection` | `side`, `pick` | yes | team (moneyline/spread), `over`/`under` (totals, team totals, props), `draw` |
| `odds` | `price` | yes | American (`-110`, `+150`) or decimal (`1.91`) |
| `line` | `points`, `handicap` | spreads, totals, props | spread from the selection's side (`-7.5`), or the total/prop line |
| `participant` | `player`, `team` | props, team totals | player name for props; team for team totals |
| `period` | | no | `game` (default), `1h`, `2h`, `q1`–`q4`, `p1`–`p3` (`"1st half"`, `"1st period"` also work) |
| `alt` | `alternate` | no | `true` for an alternate line (implied by `alt_*` markets) |
| `start` | `start_time` | no | ISO tip/kickoff time (UTC). Otherwise `date` (ET `YYYY-MM-DD`), else the price time's ET date |
| `ts` | | no | ISO time the price was seen (default: the file's modified time). |
| `source` | | no | where the drop came from, e.g. `web_loggedout` (default: the adapter's `source`, `file_inbox`) |

Example CSV:

```csv
league,event,market,selection,line,participant,odds,start
nba,DEN @ PHI,points,over,26.5,Nikola Jokic,-115,2026-12-03T00:10:00Z
nba,DEN @ PHI,alt_spread,PHI,9.5,,-250,2026-12-03T00:10:00Z
nba,DEN @ PHI,team_total,under,117.5,DEN,-110,2026-12-03T00:10:00Z
nhl,BOS @ NYR,sog,over,3.5,David Pastrnak,+105,2026-12-03T00:00:00Z
```

Matching: a row is compared with the fair price for the same event, market, period, selection, line and (for
props) player (names normalized: accents, suffixes and punctuation ignored). Rows with no sharp/exchange fair price
at that exact line are skipped. Prices must be fresh: drop them within a few minutes of reading them.
