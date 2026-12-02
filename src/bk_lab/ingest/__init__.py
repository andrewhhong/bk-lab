"""Ingest adapters (sharp/exchange/schedule sources). Sportsbook boards to scan live in bk_lab.books. Importing this package registers all built-in adapters.

To add a source (e.g. a paid odds API later): create a module with a class that has `name`, `leagues`
and `fetch(league, **kwargs) -> list[PriceRow]`, decorate it with @register, and import it below.
"""

from bk_lab.ingest import espn, kalshi, pinnacle, polymarket  # noqa: F401
from bk_lab.ingest.base import Adapter, PriceRow, adapters, get_adapter  # noqa: F401
