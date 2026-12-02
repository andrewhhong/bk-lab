import datetime as dt
import json
import math

import pytest

from bk_lab import config, db, odds, sizing
from bk_lab.books.file_inbox import FileInboxBook, parse_records
from bk_lab.ingest.base import PriceRow
from bk_lab.scan import boost, edges

# ---------------------------------------------------------------- sizing


def test_kelly_fraction():
    assert math.isclose(sizing.kelly_fraction(0.55, 2.0), 0.10)
    assert sizing.kelly_fraction(0.4, 2.0) < 0


def test_size_floor_cap_and_no_edge():
    assert sizing.size(0.45, 2.0, 1000).stake == 0  # no edge
    s = sizing.size(0.51, 2.0, 1000)  # f=0.02 -> 1/4 -> $5
    assert s.stake == 5 and math.isclose(s.raw, 5.0)
    s = sizing.size(0.505, 2.0, 1000)  # raw $2.50 -> floored
    assert s.stake == 5 and "floored" in s.note
    s = sizing.size(0.6, 2.0, 1000, cap=10)  # raw $50 -> cap
    assert s.stake == 10 and "capped" in s.note
    assert sizing.size(0.6, 2.0, 1000).stake == 50


# ---------------------------------------------------------------- boosts


def test_boosted_decimal():
    assert math.isclose(boost.boosted_decimal(3.0, 0.5), 4.0)  # profit 2 -> 3
    assert math.isclose(boost.boosted_decimal(odds.american_to_decimal(-110), 0.0), odds.american_to_decimal(-110))
    with pytest.raises(ValueError):
        boost.boosted_decimal(1.0, 0.2)


def test_single_boost_positive_ev():
    # +100 bet with fair 0.48; 30% boost -> decimal 2.3; EV = 0.48*2.3-1 = +10.4%
    e = boost.evaluate(2.0, 0.30, [boost.Leg("DEN ML", 0.48)], max_stake=25)
    assert math.isclose(e.boosted_decimal, 2.3) and math.isclose(e.ev_independent, 0.104)
    assert e.stake.stake >= 5 and e.ev_dollars > 0 and "+EV" in e.verdict


def test_single_boost_negative_ev():
    e = boost.evaluate(2.0, 0.10, [boost.Leg("x", 0.40)])
    assert e.ev_independent < 0 and "pass" in e.verdict and e.stake.stake == 0


def test_sgp_reports_lift_needed():
    legs = [boost.Leg("DEN ML", 0.68, event_key="k"), boost.Leg("Murray o24.5", 0.45, event_key="k")]
    e = boost.evaluate(odds.american_to_decimal(150), 0.25, legs)  # d_boost=2.875, be=0.3478, ind=0.306
    assert e.same_game and e.ev_independent < 0
    assert math.isclose(e.lift_needed, (1 / e.boosted_decimal) / (0.68 * 0.45) - 1)
    assert "joint prob" in e.verdict and e.stake is None
    assert "correlation NOT modelled" in boost.to_markdown(e)


def test_independent_parlay_sized():
    legs = [boost.Leg("a", 0.55, event_key="k1"), boost.Leg("b", 0.55, event_key="k2")]
    e = boost.evaluate(3.6, 0.5, legs)
    assert not e.same_game and e.stake is not None and e.ev_independent > 0


# ---------------------------------------------------------------- inbox + scanner

NOW = dt.datetime(2026, 12, 2, 20, 0, tzinfo=dt.UTC)
START = NOW + dt.timedelta(hours=4)
KEY = "nba:2026-12-02:DEN~PHI"


def test_inbox_parse_and_move(tmp_path):
    recs, errs = parse_records([
        {"League": "NBA", "Event": "Nuggets @ 76ers", "Market": "points", "Selection": "Over", "Line": "24.5",
         "Participant": "Jamal Murray", "Odds": "-115", "date": "2026-12-02"},
        {"league": "nba", "event": "DEN @ PHI", "market": "ml", "selection": "Denver Nuggets", "odds": "-200",
         "date": "2026-12-02"},
        {"league": "nba", "event": "garbage", "market": "ml", "selection": "x", "odds": "-110"},
    ], NOW, "retail", "file_inbox")
    assert len(recs) == 2 and len(errs) == 1
    assert recs[0].event_key == KEY and recs[0].market == "player_points" and recs[0].selection == "over"
    assert recs[1].selection == "DEN" and recs[1].book == "retail" and recs[1].source == "file_inbox"
    inbox = tmp_path / "bk"
    inbox.mkdir()
    (inbox / "a.json").write_text(json.dumps([{"league": "nba", "event": "DEN @ PHI", "market": "ml",
                                               "selection": "PHI", "odds": "+170", "date": "2026-12-02"}]))
    ad = FileInboxBook("retail_inbox", book="retail", inbox=inbox, source="file_inbox")
    assert len(ad.fetch_board(None)) == 1 and (inbox / "processed" / "a.json").exists()
    assert ad.fetch_board(None) == []


def _r(book, market, sel, price, line=None, part=None, ts=NOW - dt.timedelta(minutes=2)):
    return PriceRow(ts=ts, source={"retail": "file_inbox"}.get(book, book), book=book, sport="basketball",
                    league="nba", event_key=KEY, source_event_id="1", start_time=START, home="PHI", away="DEN",
                    market=market, period="game", selection=sel, participant=part, line=line, price_decimal=price,
                    price_kind="current" if book == "retail" else "live")


def test_scanner_flags_paper_logs_and_caps(con):
    am = odds.american_to_decimal
    db.insert_prices(con, [
        _r("pinnacle", "moneyline", "DEN", am(-150)), _r("pinnacle", "moneyline", "PHI", am(140)),
        _r("pinnacle", "total", "over", am(-105), 228.0), _r("pinnacle", "total", "under", am(-105), 228.0),
        _r("retail", "moneyline", "PHI", am(165)),   # fair ~0.41 -> +EV ~ +9%
        _r("retail", "moneyline", "DEN", am(-190)),  # -EV
        _r("retail", "total", "over", am(-110), 228.0),  # -EV
        # stale retail price (2h old) must be ignored
        _r("retail", "total", "under", am(150), 228.0, ts=NOW - dt.timedelta(hours=2)),
    ])
    cfg = config.Config()
    flags = edges.scan(con, cfg, NOW)
    assert [(f.market, f.selection) for f in flags] == [("moneyline", "PHI")]
    f = flags[0]
    assert f.fair_quality == "sharp" and f.edge > 0.05 and f.stake >= 5 and f.label == "estimate"
    new = edges.record(con, flags, cfg, NOW)
    assert len(new) == 1
    assert con.execute("SELECT count(*) FROM paper_trades WHERE strategy='edge_scan'").fetchone()[0] == 1
    assert edges.record(con, flags, cfg, NOW) == []  # no duplicate alert
    cfg.scan.max_alerts_per_day = 0
    con.execute("DELETE FROM alerts")
    assert edges.record(con, flags, cfg, NOW) == []  # cap respected; still paper-logged
    assert "re-check before betting" in edges.to_markdown(new, 1)


def test_positive_sgp_is_floor_staked():
    legs = [boost.Leg("a", 0.68, event_key="k"), boost.Leg("b", 0.5, event_key="k")]
    e = boost.evaluate(4.5, 0.5, legs)
    assert e.ev_independent > 0 and e.stake.stake == 5 and "floor" in e.stake.note


# ---------------------------------------------------------------- configured stake band


def test_config_band_from_lab_toml():
    cfg = config.load(config.ROOT / "config" / "lab.example.toml")
    assert cfg.sizing.bankroll == 1000.0 and cfg.sizing.min_stake == 5 and cfg.sizing.max_stake == 10
    assert cfg.sizing.kelly_fraction == 0.25


@pytest.mark.parametrize("p,d", [(0.51, 2.0), (0.55, 1.91), (0.6, 2.0), (0.9, 2.0), (0.35, 3.5), (0.3, 6.25)])
def test_stakes_always_in_band(p, d):
    s = sizing.size(p, d, 1000.0, 0.25, 5.0, 10.0)
    assert s.stake == 0 if p * d <= 1 else 5 <= s.stake <= 10


def test_band_examples():
    # 2% edge at even money: 1/4 Kelly says $0.60 -> floor $5
    assert sizing.size(0.51, 2.0, 1000.0, 0.25, 5, 10).stake == 5
    # huge edge: 1/4 Kelly says $24 -> cap $10
    s = sizing.size(0.9, 2.0, 1000.0, 0.25, 5, 10)
    assert s.stake == 10 and "capped" in s.note


def test_scanner_ranks_by_kelly_not_edge(con):
    am = odds.american_to_decimal
    db.insert_prices(con, [
        _r("pinnacle", "moneyline", "DEN", am(-150)), _r("pinnacle", "moneyline", "PHI", am(140)),
        _r("retail", "moneyline", "PHI", am(180)),  # edge ~+14% at +180 -> Kelly ~8%
        _r("pinnacle", "total", "over", am(-300), 228.0), _r("pinnacle", "total", "under", am(250), 228.0),
        _r("retail", "total", "over", am(-200), 228.0),  # edge ~+9.5% at -200 -> Kelly ~19%
    ])
    flags = edges.scan(con, config.Config(), NOW)
    assert len(flags) == 2
    by = {f.market: f for f in flags}
    assert by["moneyline"].edge > by["total"].edge and by["total"].kelly > by["moneyline"].kelly
    assert flags[0].market == "total" and all(5 <= f.stake <= 10 for f in flags)


def test_watch_tier_logged_never_alerted(con):
    am = odds.american_to_decimal
    # Pinnacle -110/-110 on the total (fair 0.5 after devig): retail +104 -> EV +2.0%; retail -101 under... use +102 (1.0%)
    db.insert_prices(con, [
        _r("pinnacle", "total", "over", am(-110), 228.0), _r("pinnacle", "total", "under", am(-110), 228.0),
        _r("pinnacle", "moneyline", "DEN", am(-150)), _r("pinnacle", "moneyline", "PHI", am(140)),
        _r("retail", "moneyline", "PHI", am(165)),        # edge (~+9%)
        _r("retail", "total", "over", am(103), 228.0),    # EV +1.5% -> watch
        _r("retail", "total", "under", am(-105), 228.0),  # EV -2.4% -> neither
    ])
    cfg = config.Config()
    flags, watch = edges.scan_tiers(con, cfg, NOW)
    assert [(f.market, f.tier) for f in flags] == [("moneyline", "edge")]
    assert [(f.market, f.selection, f.tier) for f in watch] == [("total", "over", "watch")]
    assert 0.01 <= watch[0].edge < 0.02 and watch[0].trade_id.startswith("ew_")
    assert edges.scan(con, cfg, NOW) == flags  # scan() is unchanged: edges only
    new = edges.record(con, flags + watch, cfg, NOW)  # watch flags passed by mistake are still never alerted
    assert [f.tier for f in new] == ["edge"]
    edges.record_watch(con, watch)
    got = dict(con.execute("SELECT strategy, count(*) FROM paper_trades GROUP BY 1").fetchall())
    assert got == {"edge_scan": 1, "edge_watch": 1}
    cfg.scan.watch_min_edge = 0.02  # floor == min_edge disables the watchlist
    assert edges.scan_tiers(con, cfg, NOW)[1] == []


def test_scheduled_record_paper_logs_without_alerts_and_stats(con):
    am = odds.american_to_decimal
    db.insert_prices(con, [
        _r("pinnacle", "moneyline", "DEN", am(-150)), _r("pinnacle", "moneyline", "PHI", am(140)),
        _r("retail", "moneyline", "PHI", am(165)), _r("retail", "moneyline", "DEN", am(-190)),
        _r("retail", "total", "over", am(-110), 231.5),  # no fair price at this line
    ])
    cfg = config.Config()
    stats: dict = {}
    flags, _ = edges.scan_tiers(con, cfg, NOW, stats=stats)
    assert stats["book_fresh"] == 3 and stats["book_matched"] == 2
    assert stats["by_league"] == {"nba": {"main": [3, 2]}}
    assert edges.record(con, flags, cfg, NOW, alert=False) == []
    assert con.execute("SELECT count(*) FROM paper_trades WHERE strategy='edge_scan'").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM alerts").fetchone()[0] == 0
    assert len(edges.record(con, flags, cfg, NOW)) == 1  # the operator's own scan still gets the alert
