"""Generic sportsbook board interface.

A sportsbook adapter returns a book's whole board (main lines, alternates, team totals, player props) for some
leagues as normalized rows. Core code (fair/, scan/, clv/, feed) only ever sees those rows, never a book's API:

    class MyBook:
        name = "my_book"            # adapter instance name (the [books.<name>] key in config/lab.toml)
        book = "somebook"           # value written to odds_snapshots.book
        def fetch_board(self, leagues: list[str] | None) -> list[OddsRow]: ...

Adapters are loaded by name from config (books/loader.py): a built-in generic adapter ("file_inbox") or a plugin
class given as "module:Class". Book-specific code (endpoints, headers, ID maps, parsing) belongs in a plugin
module, e.g. under the repo's private/ directory, which core code never imports directly.

OddsRow is the same normalized row the ingest adapters write (ingest/base.py PriceRow); see that module for the
market/period/selection vocabulary. Alternate lines set is_alternate=True and keep market spread/total/team_total.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from bk_lab.ingest.base import PriceRow

OddsRow = PriceRow


@runtime_checkable
class SportsbookAdapter(Protocol):
    name: str
    book: str

    def fetch_board(self, leagues: list[str] | None = None) -> list[OddsRow]:
        """Return the current board for `leagues` (None = every league the adapter has)."""
        ...
