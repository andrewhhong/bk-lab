import datetime as dt
import math

from bk_lab import db, odds
from bk_lab.fair import engine
from bk_lab.ingest.base import PriceRow

T = dt.datetime(2026, 12, 2, 20, 0, tzinfo=dt.UTC)
KEY = "nba:2026-12-02:DEN~PHI"


def row(book, market, sel, price=None, line=None, bid=None, ask=None, vol=None, ts=T, part=None, kind="live"):
    src = "espn" if book == "retail" else book
    return PriceRow(ts=ts, source=src, book=book, sport="basketball", league="nba", event_key=KEY,
                    source_event_id="x", start_time=T + dt.timedelta(hours=4), home="PHI", away="DEN",
                    market=market, period="game", selection=sel, participant=part, line=line, price_decimal=price,
                    prob_bid=bid, prob_ask=ask, volume=vol, price_kind=kind)


def test_pool_two_way_logodds():
    b1 = engine.BookProb("a", {"x": 0.6, "y": 0.4}, 1.0, T)
    b2 = engine.BookProb("b", {"x": 0.7, "y": 0.3}, 1.0, T)
    p = engine.pool([b1, b2])
    expect = 1 / (1 + math.exp(-(math.log(0.6 / 0.4) + math.log(0.7 / 0.3)) / 2))
    assert math.isclose(p["x"], expect) and math.isclose(p["x"] + p["y"], 1)
    assert engine.pool([engine.BookProb("bk", {"x": 0.9, "y": 0.1}, 0.0, T)]) == {}


def test_pool_three_way_sums_to_one():
    b = [engine.BookProb("a", {"h": .5, "d": .25, "a": .25}, 1, T), engine.BookProb("b", {"h": .4, "d": .3, "a": .3}, 2, T)]
    p = engine.pool(b)
    assert math.isclose(sum(p.values()), 1) and p["h"] > p["a"]


def test_over_tax_shift():
    assert math.isclose(engine.over_tax(0.5, 0.017), 0.5 - 0.017, abs_tol=2e-4)  # 1.7pp lower at 50%
    assert engine.over_tax(0.5, 0) == 0.5
    assert engine.over_tax(0.3, 0.017) < 0.3


def test_fair_lines_consensus_excludes_retail_and_filters(con):
    am = odds.american_to_decimal
    rows = [
        row("pinnacle", "moneyline", "DEN", am(-210)), row("pinnacle", "moneyline", "PHI", am(190)),
        row("kalshi", "moneyline", "DEN", bid=0.68, ask=0.69, vol=5000),
        row("kalshi", "moneyline", "PHI", bid=0.31, ask=0.32, vol=5000),
        # wide exchange quote -> excluded
        row("polymarket", "moneyline", "DEN", bid=0.50, ask=0.80, vol=5000),
        row("polymarket", "moneyline", "PHI", bid=0.20, ask=0.50, vol=5000),
        row("retail", "moneyline", "DEN", am(-300), kind="current"),
        row("retail", "moneyline", "PHI", am(240), kind="current"),
        # stale pinnacle total (2h old) -> excluded by max_age
        row("pinnacle", "total", "over", 1.9, 228.0, ts=T - dt.timedelta(hours=2)),
        row("pinnacle", "total", "under", 1.95, 228.0, ts=T - dt.timedelta(hours=2)),
        # future row -> excluded (no look-ahead)
        row("pinnacle", "moneyline", "DEN", 1.01, ts=T + dt.timedelta(minutes=5)),
    ]
    db.insert_prices(con, rows)
    fl = engine.fair_lines(con, KEY, T)
    assert [f.market for f in fl] == ["moneyline"]
    ml = fl[0]
    books = {b.book: b for b in ml.books}
    assert set(books) == {"pinnacle", "kalshi", "retail"} and books["retail"].weight == 0
    pin = books["pinnacle"].probs["DEN"]
    assert min(pin, 0.685) - 1e-9 <= ml.probs["DEN"] <= max(pin, 0.685) + 1e-9
    assert ml.label == "estimate"


def test_retail_only_prop_gets_over_tax(con):
    db.insert_prices(con, [row("retail", "player_points", "over", 1.909, 20.5, part="Jamal Murray", kind="current"),
                           row("retail", "player_points", "under", 1.909, 20.5, part="Jamal Murray", kind="current")])
    f = engine.fair_lines(con, KEY, T)[0]
    assert f.probs["over"] < 0.5 and any("over-tax" in a for a in f.adjustments)
    assert any("retail-only" in a for a in f.adjustments)


def test_spread_grouping_and_interpolation(con):
    rows = []
    for ln, p in ((4.5, 0.58), (6.5, 0.52)):
        rows += [row("kalshi", "spread", "DEN", line=-ln, bid=p - 0.005, ask=p + 0.005, vol=2000),
                 row("kalshi", "spread", "PHI", line=ln, bid=1 - p - 0.005, ask=1 - p + 0.005, vol=2000)]
    db.insert_prices(con, rows)
    fl = engine.fair_lines(con, KEY, T)
    assert {(f.line_key, f.fav) for f in fl} == {(4.5, "DEN"), (6.5, "DEN")}
    assert math.isclose(engine.fair_at(fl, "spread", "game", "DEN", -6.5)[0], 0.52)
    p, how = engine.fair_at(fl, "spread", "game", "DEN", -5.5)
    assert 0.52 < p < 0.58 and how.startswith("interpolated")
    assert math.isclose(engine.fair_at(fl, "spread", "game", "PHI", 6.5)[0], 0.48)
    assert engine.fair_at(fl, "spread", "game", "DEN", -20.5) is None
