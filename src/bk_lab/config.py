"""Lab configuration: config/lab.toml (local, not committed; no secrets) with code defaults."""

from __future__ import annotations

import datetime as dt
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


@dataclass(frozen=True)
class Sweep:
    """A daily ET window with its own EV floor ([scan.sweeps.<name>]). While it is open, a pick must clear
    max(its class bar, min_edge) to be an edge; picks between the two are deferred to the watch tier.
    start_et > end_et wraps midnight."""
    name: str
    start_et: dt.time
    end_et: dt.time
    min_edge: float


@dataclass
class KalshiPilot:
    """Kalshi-exact exchange-fair pilot ([kalshi_pilot]): picks priced off an exact Kalshi line with no sharp-book
    price behind them. Off by default; logged under their own strategy and tag, never mixed into edge_scan.
    It lifts the exchange-only hold, so it only has picks to tag while scan.edge_requires_sharp is on."""
    enabled: bool = False
    tag: str = "kalshi_exact_100"  # paper_trades.pilot; names the cohort (the 100-pick run)
    min_edge: float = 0.0325
    max_decimal: float = 2.20  # +120
    stake: float = 5.0  # flat
    max_picks: int = 100  # distinct picks tagged before the pilot closes itself (0 = no cap)
    leagues: tuple[str, ...] = ("nba",)
    markets: tuple[str, ...] = ("spread", "total")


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
    # EV bars by pick class (docs/status/2026-12-25-profitability-upgrades.md). min_edge is the core bar (near-even /
    # favourite straights); a pick must clear the highest bar that applies to it (scan/bars.py). Picks at or above
    # the watch floor that miss their bar stay on the watchlist (paper only).
    prop_under_min_edge: float = 0.015  # prop Unders on a sharp fair keep the lower bar
    prop_over_min_edge: float = 0.05
    team_total_under_min_edge: float = 0.05
    longshot_decimal: float = 2.20  # prices above this (+120) are longshots
    longshot_min_edge: float = 0.0325
    boost_min_edge: float = 0.0325  # boosts / promos published to the feed
    # the bar is judged on min(EV_power, EV_multiplicative, the consensus EV), not on one de-vig method alone
    dual_devig: bool = True
    sweeps: tuple[Sweep, ...] = ()  # time-of-day EV floors; none in code, set them in lab.toml (see the example)
    # True holds a pick whose fair has no sharp-book (Pinnacle) price behind it at the watch tier (hold
    # "exchange_only"). False (default) keeps exchange-quality fairs eligible to be edges, as before.
    edge_requires_sharp: bool = False
    # injury_latency (model fairs right after injury news) is retired as a source of picks. True restores it.
    enable_injury_latency: bool = False
    # props in a game with material injury news in the last N minutes are held at the watch tier: the sharp prop
    # line needs time to reprice, so an edge against it right after news is usually a stale fair. 0 = off
    injury_news_guard_min: float = 40.0
    # yes-only scorer props (anytime touchdown / goalscorer = the over side of these markets) are paper-only
    enable_scorer_props: bool = False
    scorer_markets: tuple[str, ...] = ("player_touchdowns", "player_goals")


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
    kalshi_pilot: KalshiPilot = field(default_factory=KalshiPilot)
    # Sportsbook board adapters (src/bk_lab/books): name -> {adapter = "<builtin>" | "module:Class", ...options}
    books: dict[str, dict] = field(default_factory=dict)
    retail: Retail = field(default_factory=Retail)


def _sweeps(table: dict) -> tuple[Sweep, ...]:
    """[scan.sweeps.<name>] tables -> Sweeps. Times are "HH:MM" ET; a bad table is a config error, not a default."""
    out = []
    for name, t in table.items():
        try:
            out.append(Sweep(name, dt.time.fromisoformat(t["start_et"]), dt.time.fromisoformat(t["end_et"]),
                             float(t["min_edge"])))
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(f"[scan.sweeps.{name}] needs start_et/end_et as \"HH:MM\" and min_edge: {e}") from e
    return tuple(out)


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
        d = Scan()  # defaults for the keys lab.toml leaves out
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
            prop_under_min_edge=float(sc.get("prop_under_min_edge", d.prop_under_min_edge)),
            prop_over_min_edge=float(sc.get("prop_over_min_edge", d.prop_over_min_edge)),
            team_total_under_min_edge=float(sc.get("team_total_under_min_edge", d.team_total_under_min_edge)),
            longshot_decimal=float(sc.get("longshot_decimal", d.longshot_decimal)),
            longshot_min_edge=float(sc.get("longshot_min_edge", d.longshot_min_edge)),
            boost_min_edge=float(sc.get("boost_min_edge", d.boost_min_edge)),
            dual_devig=bool(sc.get("dual_devig", d.dual_devig)),
            sweeps=_sweeps(sc.get("sweeps", {})),
            edge_requires_sharp=bool(sc.get("edge_requires_sharp", d.edge_requires_sharp)),
            enable_injury_latency=bool(sc.get("enable_injury_latency", d.enable_injury_latency)),
            injury_news_guard_min=float(sc.get("injury_news_guard_min", d.injury_news_guard_min)),
            enable_scorer_props=bool(sc.get("enable_scorer_props", d.enable_scorer_props)),
            scorer_markets=tuple(sc.get("scorer_markets", d.scorer_markets)),
        )
    if "feed" in data:
        fd = data["feed"]
        cfg.feed = Feed(emit_clv_kind=bool(fd.get("emit_clv_kind", False)), emit_tier=bool(fd.get("emit_tier", False)))
    if "kalshi_pilot" in data:
        kp, d = data["kalshi_pilot"], KalshiPilot()
        cfg.kalshi_pilot = KalshiPilot(
            enabled=bool(kp.get("enabled", d.enabled)), tag=str(kp.get("tag", d.tag)),
            min_edge=float(kp.get("min_edge", d.min_edge)), max_decimal=float(kp.get("max_decimal", d.max_decimal)),
            stake=float(kp.get("stake", d.stake)), max_picks=int(kp.get("max_picks", d.max_picks)),
            leagues=tuple(kp.get("leagues", d.leagues)), markets=tuple(kp.get("markets", d.markets)))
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
