"""Lab configuration: config/lab.toml (local, not committed; no secrets) with code defaults."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Sizing:
    kelly_fraction: float = 0.25  # default: 1/4 Kelly
    min_stake: float = 5.0  # $5 floor
    max_stake: float | None = 10.0  # $10 cap; units should scale only after CLV earns trust
    bankroll: float = 1000.0  # Notional bankroll (placeholder); Kelly only ranks/chooses within [min, max]


@dataclass
class Scan:
    min_edge: float = 0.02  # current manual rule: retail beats fair by ~2%+
    max_alerts_per_day: int = 5  # account protection: never bulk-snipe; every flag is still paper-logged
    max_book_age_min: float = 20.0
    require_quality: tuple[str, ...] = ("sharp", "exchange")
    max_decimal: float = 3.0  # longshot cap (+200); docs/research/backtest-retail-vs-sharp.md
    watch_min_edge: float = 0.01  # near-edges in [watch_min_edge, min_edge): feed watchlist only, never alerted
    # Book ids (odds_snapshots.book) treated as the target retail book when scanning for edges.
    target_books: tuple[str, ...] = ("retail",)


@dataclass
class Retail:
    """How ESPN display odds are labelled.

    espn_provider_map maps a normalised ESPN provider display name -> odds_snapshots.book.
    The public default only maps the bundled test fixture ("ExampleBook"). Add more names in
    your local config/lab.toml.
    """
    book: str = "retail"
    espn_provider_map: dict[str, str] = field(default_factory=lambda: {"examplebook": "retail"})


@dataclass
class Feed:
    emit_clv_kind: bool = False  # gate for clv[].kind until your consumer's schema copy accepts it
    emit_tier: bool = False  # gate for suggestions[].tier (edge|watch) + watchlist rows until your consumer accepts it


@dataclass
class Config:
    db_path: Path = ROOT / "data" / "bk.duckdb"
    inbox: Path = ROOT / "data" / "inbox"
    snapshot: dict[str, list[str]] = field(default_factory=lambda: {
        "pinnacle": ["nba", "ncaab", "nhl"],
        "kalshi": ["nba", "ncaab", "nhl"],
        "polymarket": ["nba", "nhl"],
        "espn": ["nba", "ncaab", "nhl"],
    })
    sizing: Sizing = field(default_factory=Sizing)
    scan: Scan = field(default_factory=Scan)
    feed: Feed = field(default_factory=Feed)
    # Sportsbook board adapters (src/bk_lab/books): name -> {adapter = "<builtin>" | "module:Class", ...options}
    books: dict[str, dict] = field(default_factory=dict)
    retail: Retail = field(default_factory=Retail)


def load(path: Path | None = None) -> Config:
    path = path or Path(os.environ.get("BK_CONFIG", ROOT / "config" / "lab.toml"))
    cfg = Config()
    if os.environ.get("BK_DB"):
        cfg.db_path = Path(os.environ["BK_DB"])
    if not path.exists():
        return cfg
    data = tomllib.loads(path.read_text())
    if "db_path" in data and not os.environ.get("BK_DB"):
        p = Path(data["db_path"])
        cfg.db_path = p if p.is_absolute() else ROOT / p
    if "snapshot" in data:
        cfg.snapshot = {k: list(v) for k, v in data["snapshot"].items()}
    if "sizing" in data:
        s = data["sizing"]
        cfg.sizing = Sizing(
            kelly_fraction=float(s.get("kelly_fraction", 0.25)),
            min_stake=float(s.get("min_stake", 5.0)),
            max_stake=float(s["max_stake"]) if s.get("max_stake") not in (None, "", 0) else 10.0,
            bankroll=float(s.get("bankroll", s.get("notional_bankroll", 1000.0))),
        )
    if "scan" in data:
        sc = data["scan"]
        books = sc.get("target_books", ("retail",))
        if isinstance(books, str):
            books = [books]
        cfg.scan = Scan(
            min_edge=float(sc.get("min_edge", 0.02)),
            max_alerts_per_day=int(sc.get("max_alerts_per_day", 5)),
            max_book_age_min=float(sc.get("max_book_age_min", 20.0)),
            require_quality=tuple(sc.get("require_quality", ("sharp", "exchange"))),
            max_decimal=float(sc.get("max_decimal", 3.0)),
            watch_min_edge=float(sc.get("watch_min_edge", 0.01)),
            target_books=tuple(books),
        )
    if "feed" in data:
        fd = data["feed"]
        cfg.feed = Feed(emit_clv_kind=bool(fd.get("emit_clv_kind", False)), emit_tier=bool(fd.get("emit_tier", False)))
    if "retail" in data:
        r = data["retail"]
        raw_map = r.get("espn_provider_map", {"examplebook": "retail"})
        cfg.retail = Retail(
            book=str(r.get("book", "retail")),
            espn_provider_map={str(k).lower().replace(" ", ""): str(v) for k, v in dict(raw_map).items()},
        )
    if "books" in data:
        cfg.books = {k: dict(v) for k, v in data["books"].items()}
    return cfg
