import datetime as dt
import math

import pytest

from bk_lab import betlog, db, odds
from bk_lab.clv import core, pipeline
from bk_lab.ingest.base import PriceRow
from bk_lab.ingest.espn import EventRow

# ---------------------------------------------------------------- math


def test_clv_definitions_agree():
    p_close, d = 0.55, 1.95
    assert math.isclose(core.clv(p_close, d), d / (1 / p_close) - 1)
    assert math.isclose(core.clv_pp(p_close, d), 0.55 - 1 / 1.95)
    assert math.isclose(core.clv_log(p_close, d), math.log(1 + core.clv(p_close, d)))
    with pytest.raises(ValueError):
        core.clv(1.2, 2.0)


def test_summary_and_clustering():
    s = core.summarize([0.02] * 10 + [-0.01] * 10, events=[f"e{i // 2}" for i in range(20)])
    assert s.n == 20 and s.n_events == 10 and math.isclose(s.mean, 0.005) and s.beat_rate == 0.5
    assert "insufficient" in s.verdict()
    assert core.summarize([]).n == 0
    assert "no variance" in core.summarize([0.01] * 40, [str(i) for i in range(40)]).verdict()
    # strong consistent edge -> positive verdict once n >= 30
    vals = [0.03 + 0.01 * ((i % 5) - 2) for i in range(60)]
    s2 = core.summarize(vals, [str(i) for i in range(60)])
    assert s2.t > 2 and "positive" in s2.verdict()


def test_bets_needed():
    assert core.bets_needed(0.02, 0.10) == 100  # (2*0.10/0.02)^2
    assert core.bets_needed(0.01, 0.10) == 400


# ---------------------------------------------------------------- settlement & parsing


@pytest.mark.parametrize("market,sel,line,expect", [
    ("moneyline", "DET", None, "win"), ("moneyline", "MEM", None, "loss"),
    ("spread", "DET", -6.5, "win"), ("spread", "DET", -7.0, "push"), ("spread", "MEM", 6.5, "loss"),
    ("total", "over", 210.5, "win"), ("total", "under", 210.5, "loss"), ("total", "over", 211.0, "push"),
    ("moneyline", "draw", None, "loss"), ("player_points", "over", 20.5, None),
])
def test_settle_outcome(market, sel, line, expect):
    assert pipeline.settle_outcome(market, sel, line, "DET", "MEM", 109, 102) == expect


@pytest.mark.parametrize("text,expect", [
    ("DET -6.5", ("spread", "DET", -6.5, None)),
    ("Pistons +3", ("spread", "DET", 3.0, None)),
    ("Over 224.5", ("total", "over", 224.5, None)),
    ("u 210", ("total", "under", 210.0, None)),
    ("BOS ML", ("moneyline", "BOS", None, None)),
    ("Jamal Murray Over 24.5 Points", ("player_points", "over", 24.5, "Jamal Murray")),
])
def test_parse_selection(text, expect):
    pb = betlog.parse_selection(text, "nba")
    assert (pb.market, pb.selection, pb.line, pb.participant) == expect


def test_parse_selection_unknown():
    assert betlog.parse_selection("3-leg SGP", "nba") is None


# ---------------------------------------------------------------- end to end

START = dt.datetime(2026, 12, 3, 0, 0, tzinfo=dt.UTC)
KEY = "nba:2026-12-02:DET~MEM"


def _row(book, market, sel, price, line=None, ts=START - dt.timedelta(minutes=5), kind="live"):
    return PriceRow(ts=ts, source="espn" if book == "retail" else book, book=book, sport="basketball",
                    league="nba", event_key=KEY, source_event_id="1", start_time=START, home="Detroit Pistons",
                    away="Memphis Grizzlies", market=market, period="game", selection=sel, line=line,
                    price_decimal=price, price_kind=kind)


def test_close_capture_grade_settle(con, tmp_path):
    am = odds.american_to_decimal
    db.insert_prices(con, [
        # early prices (bet time) and the pre-start close; only the latter should form the close
        _row("pinnacle", "spread", "DET", am(-105), -6.5, ts=START - dt.timedelta(hours=5)),
        _row("pinnacle", "spread", "MEM", am(-105), 6.5, ts=START - dt.timedelta(hours=5)),
        _row("pinnacle", "spread", "DET", am(-125), -6.5), _row("pinnacle", "spread", "MEM", am(115), 6.5),
        _row("pinnacle", "total", "over", am(-108), 216.5), _row("pinnacle", "total", "under", am(-102), 216.5),
        _row("pinnacle", "moneyline", "DET", am(-260)), _row("pinnacle", "moneyline", "MEM", am(230)),
        # after start: must be ignored by the close
        _row("pinnacle", "moneyline", "DET", am(-900), ts=START + dt.timedelta(minutes=20)),
        _row("pinnacle", "moneyline", "MEM", am(600), ts=START + dt.timedelta(minutes=20)),
    ])
    out = pipeline.capture_closes(con, as_of=START + dt.timedelta(minutes=30))
    assert out[KEY] == 6
    assert pipeline.capture_closes(con, as_of=START + dt.timedelta(minutes=35)) == {}  # idempotent
    det_ml = con.execute("SELECT fair_prob, quality FROM closes WHERE market='moneyline' AND selection='DET'").fetchone()
    assert 0.7 < det_ml[0] < 0.75 and det_ml[1] == "sharp"

    p = tmp_path / "bets.csv"
    p.write_text("Date,Game,Pick,Odds,Risk,Status\n"
                 "2026-12-02 18:00,MEM @ DET,DET -6.5,-110,10,\n"
                 "2026-12-02 18:00,MEM @ DET,DET -5.5,-120,10,\n"    # interpolated vs -6.5 only? -> no neighbour
                 "2026-12-02 18:00,MEM @ DET,Over 216.5,-110,5,\n")
    betlog.import_csv(con, p)
    assert betlog.link_bets(con) == 3
    assert pipeline.grade(con, "bet_log") == 2  # -5.5 has no bracketing close line -> ungraded
    clv = dict(con.execute("SELECT selection, clv FROM bet_log WHERE clv IS NOT NULL").fetchall())
    # bet DET -6.5 at -110, closed -125/+115 -> positive CLV
    assert clv["DET -6.5"] > 0.02
    from bk_lab.fair import devig
    p_over = devig.power([am(-108), am(-102)])[0]
    assert clv["Over 216.5"] == pytest.approx(p_over * am(-110) - 1)

    resolve_ev = EventRow(KEY, "espn", "1", "basketball", "nba", START, "Detroit Pistons", "Memphis Grizzlies",
                          "DET", "MEM", "post", "Final", 112, 104, START)
    db.upsert_events(con, [resolve_ev])
    from bk_lab.fair import resolve
    resolve.resolve(con, "nba")
    assert pipeline.settle(con, "bet_log") == 3
    res = dict(con.execute("SELECT selection, result FROM bet_log").fetchall())
    assert res == {"DET -6.5": "win", "DET -5.5": "win", "Over 216.5": "loss"}
    assert con.execute("SELECT pnl FROM bet_log WHERE selection='DET -6.5'").fetchone()[0] == pytest.approx(9.09)


def test_report_builds_and_renders(con, tmp_path):
    from bk_lab.clv import report
    con.execute("""INSERT INTO paper_trades (trade_id, flagged_at, strategy, event_key, market, selection_code,
                   price_taken, clv, close_quality, result, stake, pnl)
                   SELECT 't' || i, now(), 'edge_scan', 'e' || (i % 20), 'moneyline', 'X', 2.0,
                          0.02 + 0.01 * ((i % 5) - 2), CASE WHEN i % 7 = 0 THEN 'thin' ELSE 'sharp' END,
                          'win', 5, 5 FROM range(70) t(i)""")
    md, _ = report.write(con, tmp_path)
    text = md.read_text()
    assert "edge_scan" in text and "thin" in text and "t (clustered)" in text
    s = report.build(con)["paper_trades"][0]
    assert s["n_headline"] == 60 and s["n_thin_close_excluded"] == 10 and s["t_clustered"] > 2


def test_dashboard_renders_empty_and_populated(con, tmp_path):
    from bk_lab.clv import dashboard
    html_empty = dashboard.build_html(con)
    assert "bk-lab dashboard" in html_empty and "none yet" in html_empty
    con.execute("""INSERT INTO paper_trades (trade_id, flagged_at, strategy, event_key, market, selection_code,
                   price_taken, clv, close_quality, result, stake, pnl)
                   SELECT 't' || i, now(), 'edge_scan', 'e' || i, 'moneyline', 'X', 2.0, 0.01, 'sharp', 'win', 5, 5
                   FROM range(40) t(i)""")
    p = dashboard.write(con, tmp_path)
    assert "edge_scan" in p.read_text() and "<script" not in p.read_text()
