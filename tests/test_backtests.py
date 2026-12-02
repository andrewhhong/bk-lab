import math

from test_injury import _team

from bk_lab.backtest import injury_eval, retail_vs_sharp
from bk_lab.clv import core
from bk_lab.fair import devig

CSV = """Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR,PSH,PSD,PSA,PSCH,PSCD,PSCA,B365H,B365D,B365A,P>2.5,P<2.5,PC>2.5,PC<2.5,B365>2.5,B365<2.5
E0,01/01/2025,A,B,2,1,H,2.00,3.50,4.00,1.90,3.60,4.40,2.20,3.30,3.60,1.95,1.95,1.90,2.00,1.80,2.00
E0,02/01/2025,C,D,0,0,D,1.50,4.00,7.00,,,,1.50,4.00,6.50,2.0,1.9,2.0,1.9,2.0,1.8
"""


def test_retail_vs_sharp_point_in_time_and_grading():
    opps = retail_vs_sharp.opportunities(CSV, "E0", "2425", min_edge=-1)
    # row 2 has no Pinnacle close for 1X2 -> only its O/U market is used
    assert {(o.match, o.market) for o in opps} == {("A v B", "1x2"), ("A v B", "ou25"), ("C v D", "ou25")}
    home = next(o for o in opps if o.match == "A v B" and o.market == "1x2" and o.outcome == 0)
    p_pre = devig.shin([2.0, 3.5, 4.0])[0]
    p_close = devig.shin([1.9, 3.6, 4.4])[0]
    assert math.isclose(home.p_fair, p_pre) and math.isclose(home.edge, p_pre * 2.2 - 1)  # decision: pre-close only
    assert math.isclose(home.clv, core.clv(p_close, 2.2)) and home.won  # grading: close + result
    over = next(o for o in opps if o.match == "A v B" and o.market == "ou25" and o.outcome == 0)
    assert over.won  # 3 goals
    s = retail_vs_sharp.summarize([o for o in opps if o.edge > 0])
    assert s["n"] >= 1 and "roi_flat" in s


def test_injury_eval_point_in_time(con):
    _team(con)  # star absent from game 14 (2026-11-15) on
    rows = injury_eval.evaluate(con, min_mpg=28, min_played=5)
    assert rows and all(r.game_date >= "2026-11-15" for r in rows)
    # no look-ahead: at the k-th absence the model has seen exactly k prior games without the star
    yan = sorted({(r.game_date, r.n_without_prior) for r in rows if r.player == "Yan Wing" and r.stat == "pts"})
    assert [n for _, n in yan] == list(range(len(yan)))
    s = injury_eval.summarize(rows, "pts")
    assert s["n"] == len([r for r in rows if r.stat == "pts"]) and s["bias_naive"] > 0
