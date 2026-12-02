import datetime as dt

from bk_lab import config, db, odds
from bk_lab.backtest import replay
from bk_lab.ingest.base import PriceRow
from bk_lab.scan import edges

T0 = dt.datetime(2026, 12, 2, 18, 0, tzinfo=dt.UTC)
START = T0 + dt.timedelta(hours=3)
KEY = "nba:2026-12-02:DEN~PHI"


def r(book, market, sel, price, line=None, ts=T0):
    return PriceRow(ts=ts, source="file_inbox" if book == "retail" else book, book=book, sport="basketball",
                    league="nba", event_key=KEY, source_event_id="1", start_time=START, home="PHI", away="DEN",
                    market=market, period="game", selection=sel, line=line, price_decimal=price,
                    price_kind="current" if book == "retail" else "live")


def _seed(con):
    am = odds.american_to_decimal
    db.insert_prices(con, [
        r("pinnacle", "moneyline", "DEN", am(-150)), r("pinnacle", "moneyline", "PHI", am(140)),
        r("retail", "moneyline", "PHI", am(165)), r("retail", "moneyline", "DEN", am(-190)),
        # close: Pinnacle moves to PHI (our side) just before start
        r("pinnacle", "moneyline", "DEN", am(-120), ts=START - dt.timedelta(minutes=3)),
        r("pinnacle", "moneyline", "PHI", am(110), ts=START - dt.timedelta(minutes=3)),
        r("retail", "moneyline", "PHI", am(105), ts=START - dt.timedelta(minutes=3)),
        r("retail", "moneyline", "DEN", am(-125), ts=START - dt.timedelta(minutes=3)),
    ])


def test_replay_flags_once_and_grades(con):
    _seed(con)
    out = replay.run(con, config.Config(), T0 - dt.timedelta(minutes=1), START + dt.timedelta(hours=1))
    assert out["flags"] == 1 and out["graded"] == 1
    row = con.execute("SELECT selection_code, price_taken, clv, close_quality FROM backtest_trades").fetchone()
    assert row[0] == "PHI" and row[1] == odds.american_to_decimal(165) and row[2] > 0.1 and row[3] == "sharp"
    assert out["stats"][0]["n_graded"] == 1
    assert con.execute("SELECT count(*) FROM paper_trades").fetchone()[0] == 0  # replay never touches live log


def test_no_lookahead(con):
    _seed(con)
    before = [(f.selection, f.book_decimal, round(f.fair_prob, 6)) for f in edges.scan(con, config.Config(), T0)]
    # add prices stamped AFTER T0 that would change everything if visible
    db.insert_prices(con, [r("pinnacle", "moneyline", "DEN", 1.05, ts=T0 + dt.timedelta(minutes=1)),
                           r("pinnacle", "moneyline", "PHI", 12.0, ts=T0 + dt.timedelta(minutes=1)),
                           r("retail", "moneyline", "DEN", 3.0, ts=T0 + dt.timedelta(minutes=1))])
    after = [(f.selection, f.book_decimal, round(f.fair_prob, 6)) for f in edges.scan(con, config.Config(), T0)]
    assert before == after and before


def test_odds_cap(con):
    am = odds.american_to_decimal
    db.insert_prices(con, [r("pinnacle", "moneyline", "DEN", am(-400)), r("pinnacle", "moneyline", "PHI", am(320)),
                           r("retail", "moneyline", "PHI", am(400))])  # +EV but a longshot
    cfg = config.Config()
    assert edges.scan(con, cfg, T0 + dt.timedelta(minutes=1)) == []
    cfg.scan.max_decimal = 10
    assert len(edges.scan(con, cfg, T0 + dt.timedelta(minutes=1))) == 1
