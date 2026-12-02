import math

import pytest

from bk_lab import betlog


def test_parse_price():
    assert betlog.parse_price("+150") == (2.5, 150.0)
    d, a = betlog.parse_price("-110")
    assert math.isclose(d, 1 + 100 / 110) and a == -110
    d, a = betlog.parse_price("1.91")
    assert d == 1.91 and math.isclose(a, -100 / 0.91)
    assert betlog.parse_price("150")[0] == 2.5  # unsigned American
    with pytest.raises(ValueError):
        betlog.parse_price("0.5")


def test_settle_pnl():
    assert betlog.settle_pnl("win", 10, 2.5) == 15.0
    assert betlog.settle_pnl("loss", 10, 2.5) == -10.0
    assert betlog.settle_pnl("push", 10, 2.5) == 0.0
    assert betlog.settle_pnl("pending", 10, 2.5) is None


def test_import_csv_aliases_and_idempotent(con, tmp_path):
    p = tmp_path / "bets.csv"
    p.write_text(
        "Date,Game,Pick,Odds,Risk,Status,Boost,Sportsbook Ref\n"
        "2026-11-30 19:00,MEM @ DET,DET -6.5,-110,$10.00,Won,,A1\n"
        "2026-11-30 20:00,DEN @ PHI,Over 224.5,+105,5,lost,,A2\n"
        "2026-12-01 20:00,BOS @ DAL,BOS ML,+200,5,,30%,A3\n"
        "2026-12-01 20:00,bad row,x,,5,,,A4\n"
    )
    rep = betlog.import_csv(con, p)
    assert rep.inserted == 3 and len(rep.errors) == 1 and "Sportsbook Ref" in rep.unmapped_columns
    rows = dict(con.execute("SELECT selection, pnl FROM bet_log").fetchall())
    assert math.isclose(rows["DET -6.5"], 9.09)
    assert rows["Over 224.5"] == -5.0
    assert rows["BOS ML"] is None  # pending
    boost = con.execute("SELECT boost_pct, result, book FROM bet_log WHERE selection='BOS ML'").fetchone()
    assert boost == (0.30, "pending", "retail")
    rep2 = betlog.import_csv(con, p)
    assert rep2.inserted == 0 and rep2.skipped_existing == 3


def test_explicit_bet_id_used(con, tmp_path):
    p = tmp_path / "b.csv"
    p.write_text("bet_id,placed_at,selection,price_taken,stake,result,pnl\nX9,2026-12-01T00:00:00Z,a,2.0,5,win,5\n")
    betlog.import_csv(con, p)
    assert con.execute("SELECT bet_id, pnl FROM bet_log").fetchone() == ("X9", 5.0)
