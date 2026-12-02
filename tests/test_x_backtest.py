import datetime as dt
import json

import httpx
import pytest
from conftest import FIX
from test_injury import _team
from test_x_signal import SOURCES, sid

from bk_lab.backtest import x_backtest as xb
from bk_lab.ingest import kalshi_history as kh_mod
from bk_lab.ingest import nba_injuries as ni
from bk_lab.ingest.base import ET
from bk_lab.ingest.http import PoliteClient
from bk_lab.models import x_signal as xs

# ---------------------------------------------------------------- budget with batched search reads


def test_search_queries_packing():
    hs = [f"handle{i:02d}" for i in range(40)]
    qs = xs.search_queries(hs, max_chars=200)
    assert all(len(q) <= 200 for q in qs) and len(qs) > 1
    assert sum(q.count("from:") for q in qs) == 40 and qs[0].startswith("from:handle00 OR from:handle01")
    assert xs.search_queries(["a"], 50, suffix="-filter:retweets") == ["from:a -filter:retweets"]


def test_budget_plan_batched_fits_and_leaves_backfill():
    p = xs.budget_plan(10)
    assert p["fits"] and p["national_queries"] == 1 and p["team_handles"] == 40
    assert p["live_total"] < 700 and p["left_for_backfill"] > 300 and p["peak_reads_per_min"] < 30
    assert all(len(q) <= 1000 for q in p["queries"]["national"] + p["queries"]["teams"])
    exact = xs.budget_plan(2, playing_teams=["DEN", "PHI", "MEM", "DET"])
    assert exact["team_handles"] == 8 and "from:nuggets" in exact["queries"]["teams"][0]
    assert xs.budget_plan(15)["fits"]


# ---------------------------------------------------------------- candidates


def test_candidates_out_and_return(con):
    _team(con, n_games=20, x_out_from=14)  # star misses g14..g19 (6 games), never returns
    ev = xb.candidates(con)
    star = [e for e in ev if e.player == "Xavier Star"]
    assert [(e.kind, e.game_date.isoformat(), e.missed) for e in star] == [("out", "2026-11-15", 6)]
    # add a return game
    con.execute("""INSERT INTO player_games SELECT 'g20', DATE '2026-11-21', NULL, 'AAA', 'BBB', TRUE, '1',
                   'Xavier Star', FALSE, FALSE, NULL, 33, 28, 6, 7, 1, 10, 3, 2, 1, 0""")
    ev = [e for e in xb.candidates(con) if e.player == "Xavier Star"]
    assert [e.kind for e in ev] == ["out", "return"] and ev[1].missed == 6


# ---------------------------------------------------------------- Kalshi history client


def _candle(t, bid, ask):
    return {"end_period_ts": int(t.timestamp()), "yes_bid": {"close_dollars": f"{bid:.4f}"},
            "yes_ask": {"close_dollars": f"{ask:.4f}"}, "price": {"close_dollars": f"{ask:.4f}"},
            "volume_fp": "10", "open_interest_fp": "100"}


def test_kalshi_history_cache_and_404_fallback(tmp_path):
    calls = []
    t0 = dt.datetime(2026, 12, 2, 18, 0, tzinfo=dt.UTC)

    def handler(req):
        calls.append(req.url.path)
        if "/series/" in req.url.path:
            return httpx.Response(404, json={"error": "not found"})
        return httpx.Response(200, json={"candlesticks": [_candle(t0, 0.40, 0.42)]})

    k = kh_mod.KalshiHistory(PoliteClient(min_interval=0, transport=httpx.MockTransport(handler)), tmp_path)
    cs = k.candles("KXNBAGAME", "T-1", t0 - dt.timedelta(hours=1), t0)
    assert len(cs) == 1 and cs[0].mid == pytest.approx(0.41) and "/historical/" in calls[-1]
    n = len(calls)
    k.candles("KXNBAGAME", "T-1", t0 - dt.timedelta(hours=1), t0)
    assert len(calls) == n  # cached, no new requests


def test_game_event_ticker(tmp_path):
    def handler(req):
        return httpx.Response(200, json={"markets": [
            {"ticker": "KXNBAGAME-26DEC01MINPOR-MIN", "event_ticker": "KXNBAGAME-26DEC01MINPOR", "yes_sub_title": "Minnesota"},
            {"ticker": "KXNBAGAME-26DEC02DENPHI-DEN", "event_ticker": "KXNBAGAME-26DEC02DENPHI", "yes_sub_title": "Denver"}]})

    k = kh_mod.KalshiHistory(PoliteClient(min_interval=0, transport=httpx.MockTransport(handler)), tmp_path)
    assert k.game_event_ticker(dt.date(2026, 12, 1), "MIN", "POR") == "KXNBAGAME-26DEC01MINPOR"
    assert k.game_event_ticker(dt.date(2026, 12, 2), "DEN", "PHI") == "KXNBAGAME-26DEC02DENPHI"
    assert k.game_event_ticker(dt.date(2026, 12, 3), "DEN", "PHI") is None


class FakeKH:
    """Minimal KalshiHistory stand-in: one game, a game market and a points ladder."""
    def __init__(self, t_post):
        self.t = t_post

    def game_event_ticker(self, d, a, b):
        return "KXNBAGAME-26DEC02AAABBB"

    def event(self, et):
        if et.startswith("KXNBAGAME"):
            return {"markets": [{"ticker": f"{et}-AAA", "yes_sub_title": "AAA"}, {"ticker": f"{et}-BBB", "yes_sub_title": "BBB"}]}
        return {"markets": [{"ticker": f"{et}-AAAYAN-20", "title": "Yan Wing: 20+ points"},
                            {"ticker": f"{et}-AAAYAN-25", "title": "Yan Wing: 25+ points"},
                            {"ticker": f"{et}-AAAXAV-25", "title": "Xavier Star: 25+ points"}]}

    def candles(self, series, ticker, start, end, period=1):
        out = []
        t = start
        while t <= end:
            mins = (t - self.t).total_seconds() / 60
            if ticker.endswith("-AAA"):
                mid = 0.60 if mins < 3 else 0.48  # game market moves 12c at +3 min
            elif ticker.endswith("YAN-20"):
                mid = 0.52 if mins < 9 else 0.66  # teammate prop moves at +9 min
            elif ticker.endswith("YAN-25"):
                mid = 0.30
            else:
                mid = 0.55
            out.append(kh_mod.Candle(t, mid - 0.005, mid + 0.005, mid, 1, 1))
            t += dt.timedelta(minutes=period)
        return [c for c in out if c.ts <= end]


def test_kalshi_reaction_minute_bracket():
    t = dt.datetime(2026, 12, 2, 22, 0, tzinfo=dt.UTC)
    r = xb.kalshi_reaction(FakeKH(t), "KXNBAGAME-26DEC02AAABBB-AAA", "KXNBAGAME", t, t + dt.timedelta(hours=2))
    assert r["lead_min_hi"] == 3 and r["lead_min_lo"] == 2 and r["cents"] == -12.0
    assert r["move_to_tip_cents"] == -12.0
    r2 = xb.kalshi_reaction(FakeKH(t), "X-AAAXAV-25", "KXNBAPTS", t, t + dt.timedelta(hours=1))
    assert "move_ts" not in r2  # never moved
    assert xb.kalshi_reaction(FakeKH(t), "x", "s", t, t - dt.timedelta(minutes=1)) is None  # post after tip


# ---------------------------------------------------------------- official reports


def test_slots_and_urls_before_after_cadence_change():
    old = dt.datetime(2025, 11, 1, 17, 20, tzinfo=ET)
    assert [s.strftime("%H:%M") for s in xb._slots(old, old + dt.timedelta(hours=2))] == ["18:00", "19:00"]
    assert xb._report_url(old.replace(minute=0)).endswith("Injury-Report_2025-11-01_05PM.pdf")
    new = dt.datetime(2026, 12, 2, 11, 20, tzinfo=ET)
    assert [s.strftime("%H:%M") for s in xb._slots(new, new + dt.timedelta(minutes=30))] == ["11:30", "11:45"]
    assert [s.strftime("%H:%M") for s in xb._slots(new, new + dt.timedelta(hours=2), 60)] == ["12:00", "13:00"]
    assert xb._report_url(new.replace(minute=15)).endswith("Injury-Report_2026-12-02_11_15AM.pdf")


def _rep(con, ts, player, status):
    con.execute("INSERT INTO injury_reports VALUES (?,?,?,?,?,?,?,?,?,?)",
                [ts, ts.date(), "", "BBB@AAA", "AAA", "AAA", player, status, "", ts])


def _empty_report(con, ts):  # a report for AAA that doesn't list the player
    _rep(con, ts, "Somebody Else", "Out")


def test_official_lead_x_first(con):
    con.execute(ni.DDL)
    post = dt.datetime(2026, 12, 2, 11, 5, tzinfo=ET)
    for m, st in ((-5, "Questionable"), (10, "Questionable"), (25, "Out")):
        _rep(con, post + dt.timedelta(minutes=m), "Xavier Star", st)
    prior, prior_ts, first, lead, checked, known = xb.official_lead(con, "Xavier Star", "AAA", "out", post)
    assert prior == "Questionable" and prior_ts == post - dt.timedelta(minutes=5)
    assert first == post + dt.timedelta(minutes=25) and lead == 25.0 and checked == 2 and known is False


def test_official_lead_already_known_is_negative(con):
    con.execute(ni.DDL)
    post = dt.datetime(2026, 12, 2, 11, 5, tzinfo=ET)
    _rep(con, post - dt.timedelta(hours=20), "Xavier Star", "Questionable")
    for h in (18, 10, 2):  # listed Out continuously from 18 h before the post
        _rep(con, post - dt.timedelta(hours=h), "Xavier Star", "Out")
    _rep(con, post + dt.timedelta(minutes=10), "Xavier Star", "Out")
    *_, lead, _, known = xb.official_lead(con, "Xavier Star", "AAA", "out", post)
    assert known is True and lead == -18 * 60


def test_official_lead_return(con):
    con.execute(ni.DDL)
    post = dt.datetime(2026, 12, 2, 11, 5, tzinfo=ET)
    _rep(con, post - dt.timedelta(minutes=5), "Xavier Star", "Out")
    _empty_report(con, post + dt.timedelta(minutes=10))  # dropped off -> available
    *_, lead, _, known = xb.official_lead(con, "Xavier Star", "AAA", "available", post)
    assert lead == 10.0 and known is False
    post2 = post + dt.timedelta(minutes=30)  # a post after he'd already come off the report
    *_, lead2, _, known2 = xb.official_lead(con, "Xavier Star", "AAA", "available", post2)
    assert known2 is True and lead2 == -20.0


def test_official_timeline_uses_cache_and_synthetic_pdf(con, tmp_path):
    pdf = (FIX / "injury_2026-12-02_11_30AM.pdf").read_bytes()
    got = []

    class R:
        def __init__(self, code, content=b""):
            self.status_code, self.content = code, content

        def raise_for_status(self):
            pass

    def get(url):
        got.append(url)
        return R(200, pdf) if url.endswith("11_30AM.pdf") else R(403)

    post = dt.datetime(2026, 12, 2, 11, 20, tzinfo=ET)
    n = xb.official_timeline(con, post, before_min=10, after_min=15, get=get, cache_dir=tmp_path, sleep=lambda s: None)
    assert n == 1 and con.execute("SELECT count(*) FROM injury_reports").fetchone()[0] == 12
    first_calls = list(got)
    got.clear()
    xb.official_timeline(con, post, before_min=10, after_min=15, get=get, cache_dir=tmp_path, sleep=lambda s: None)
    assert "11_30AM" not in " ".join(got)  # stored report is not refetched
    assert not set(got) & {u for u in first_calls if not u.endswith("11_30AM.pdf")}  # 403s remembered


# ---------------------------------------------------------------- end to end


def test_backtest_run_end_to_end(con, tmp_path, monkeypatch):
    _team(con)  # AAA box scores through 2026-11-20
    tip = dt.datetime(2026, 12, 3, 0, 30, tzinfo=dt.UTC)
    con.execute("""INSERT INTO player_games SELECT 'gX', DATE '2026-12-02', ?, 'AAA', 'BBB', TRUE, '2', 'Yan Wing',
                   TRUE, FALSE, NULL, 36, 26, 5, 3, 1, 14, 3, 2, 1, 0""", [tip])
    post = dt.datetime(2026, 12, 2, 22, 0, tzinfo=dt.UTC)  # 17:00 ET
    con.execute(ni.DDL)
    for ts, st in ((post - dt.timedelta(minutes=5), "Questionable"), (post + dt.timedelta(minutes=15), "Out")):
        con.execute("INSERT INTO injury_reports VALUES (?,?,?,?,?,?,?,?,?,?)",
                    [ts, ts.date(), "", "BBB@AAA", "AAA", "AAA", "Xavier Star", st, "", ts])
    monkeypatch.setattr(xb, "official_timeline", lambda *a, **k: 0)
    inbox = tmp_path / "backfill"
    inbox.mkdir()
    (inbox / "h.jsonl").write_text(json.dumps({"id": sid(post), "author": "AAAbeat",
                                               "created_at": "2026-12-02T22:00:00Z",
                                               "text": "Xavier Star (ankle) will not play tonight.", "url": "u"}) + "\n")
    xs.ingest(con, inbox, SOURCES, prefix="backfill/")
    res = xb.run(con, FakeKH(post))
    assert res["mentions"] == 1 and res["kalshi_rows"] >= 2
    off = con.execute("SELECT prior_status, lead_vs_official_min FROM x_backtest_official").fetchone()
    assert off == ("Questionable", 15.0)
    ev = {r[0]: r[1:] for r in con.execute(
        "SELECT role, target, lead_min_hi, cents FROM x_backtest_events").fetchall()}
    assert ev["game"] == ("AAA", 3.0, -12.0)
    assert ev["teammate"][0] == "Yan Wing" and ev["teammate"][1] == 9.0  # the 20+ rung (closest to 50%)
    s = xb.summarize(con)
    assert s["vs_official"] == {"n": 1, "median_lead_min": 15.0, "share_x_first": 1.0, "already_known": 0,
                                "no_official_listing": 0}
    assert s["kalshi_game"]["moved_2c"] == 1 and s["kalshi_teammate"]["median_lead_hi_min"] == 9.0
    pb = xb.placebo(con, FakeKH(post))
    assert pb["game"]["moved_within_5m"] == {"all_posts": 1.0, "fresh_posts": 1.0, "known_posts": None,
                                             "placebo": 0.0}
    assert pb["game"]["n_placebo"] == 3
    pg = xb.per_game(con)
    assert len(pg) == 1 and pg[0]["posts"] == 1 and pg[0]["players"] == ["Xavier Star (out)"]
    e = pg[0]["earliest"]
    assert e["median_lead_min"] == 15.0 and e["led_share"] == 1.0 and e["k_game"] == {
        "n": 1, "moved": 1, "median_min": 3.0, "median_cents": 12.0}
