import dataclasses
import datetime as dt
import json
import math

import pytest
from conftest import FIX, load

from bk_lab import config, db, odds
from bk_lab.ingest import espn_box
from bk_lab.ingest import nba_injuries as ni
from bk_lab.ingest.base import ET, PriceRow
from bk_lab.models import injury, redistribution
from bk_lab.names import norm_player


def test_names():
    assert norm_player("Jaren Jackson Jr.") == "jaren jackson"
    assert norm_player("Nikola Jokić") == "nikola jokic"
    assert ni.flip_name("Holmes II, DaRon") == "DaRon Holmes II"


def test_report_url_and_slots():
    t = dt.datetime(2026, 12, 2, 11, 30, tzinfo=ET)
    assert ni.report_url(t).endswith("Injury-Report_2026-12-02_11_30AM.pdf")
    assert ni.report_url(t.replace(hour=13, minute=0)).endswith("_01_00PM.pdf")
    slots = ni.candidate_slots(dt.datetime(2026, 12, 2, 16, 44, tzinfo=dt.UTC), 3)
    assert [s.strftime("%H:%M") for s in slots] == ["11:30", "11:15", "11:00"]


def test_parse_synthetic_pdf():
    ts, rows = ni.parse_pdf((FIX / "injury_2026-12-02_11_30AM.pdf").read_bytes())
    assert ts == dt.datetime(2026, 12, 2, 11, 30, tzinfo=ET)
    assert len(rows) == 12
    assert all(len(r.team_code) == 3 for r in rows)
    by = {r.player: r for r in rows}
    assert by["Casey Carver"].status == "Questionable"
    assert by["Casey Carver"].reason == "Injury/Illness-Right Knee Tendinopathy"  # wrapped across lines
    assert by["Dale Hollis II"].team_code == "DEN" and by["Dale Hollis II"].matchup == "DEN@PHI"
    assert not any("SUBMITTED" in r.reason for r in rows)


def test_store_report_detects_changes(con):
    _, rows = ni.parse_pdf((FIX / "injury_2026-12-02_11_15AM.pdf").read_bytes())
    t1 = dt.datetime(2026, 12, 2, 11, 15, tzinfo=ET)
    assert ni.store_report(con, t1, rows, t1) == []  # baseline
    rows2 = [dataclasses.replace(r) for r in rows]
    cade = next(r for r in rows2 if r.player == "Casey Carver")
    cade.status = "Out"
    rows2 = [r for r in rows2 if r.player != "Jordan Dunn"]  # removed from DET's list
    ch = ni.store_report(con, t1 + dt.timedelta(minutes=15), rows2, t1)
    got = {(c["player"], c["old_status"], c["new_status"]) for c in ch}
    assert got == {("Casey Carver", "Questionable", "Out"), ("Jordan Dunn", "Out", "Removed")}
    assert ni.store_report(con, t1 + dt.timedelta(minutes=15), rows2, t1) == []  # idempotent


def test_fetch_latest_skips_403(con, tmp_path):
    class R:
        def __init__(self, code, content=b""):
            self.status_code, self.content = code, content

        def raise_for_status(self):
            pass

    pdf = (FIX / "injury_2026-12-02_11_30AM.pdf").read_bytes()
    calls = []

    def get(url):
        calls.append(url)
        return R(200, pdf) if "11_30AM" in url else R(403)

    now = dt.datetime(2026, 12, 2, 16, 50, tzinfo=dt.UTC)  # 11:50 ET -> tries 11:45 (403) then 11:30
    assert ni.fetch_latest(con, get, now, tmp_path) == []
    assert len(calls) == 2 and con.execute("SELECT count(*) FROM injury_reports").fetchone()[0] == 12


def test_direction():
    assert injury.direction_of("Questionable", "Out") == "out"
    assert injury.direction_of(None, "Doubtful") == "out"
    assert injury.direction_of("Out", "Available") == "return"
    assert injury.direction_of("Out", "Out") is None
    assert injury.direction_of("Questionable", "Probable") is None


def test_espn_box_parse():
    rows = espn_box.parse_summary("401910068", load("espn_summary_401910068.json"))
    assert len(rows) == 23
    star = next(r for r in rows if r[7] == "Pat Example")
    assert star[3] == "IND" and star[4] == "CLE" and star[11:15] == (34.0, 24.0, 3.0, 2.0) and star[15] == 3
    assert any(r[9] and r[10] == "COACH'S DECISION" for r in rows)


# ---------------------------------------------------------------- synthetic team for the model

def _team(con, n_games=20, x_out_from=14):
    """Team AAA: star X (30 pts/34 min) misses games >= x_out_from; when X is out Y gains 6 pts/5 min, Z gains 2."""
    con.execute(espn_box.DDL)
    rows = []
    for g in range(n_games):
        day = dt.date(2026, 11, 1) + dt.timedelta(days=g)
        out = g >= x_out_from
        jitter = (g % 3) - 1
        for pid, name, mn, pts, reb, ast in (
            ("1", "Xavier Star", 0 if out else 34, 0 if out else 30, 0 if out else 6, 0 if out else 7),
            ("2", "Yan Wing", 32 + (5 if out else 0), 18 + (6 if out else 0) + jitter, 5, 3),
            ("3", "Zed Big", 28 + (2 if out else 0), 12 + (2 if out else 0) - jitter, 10, 2),
            ("4", "Will Bench", 20, 8, 3, 2)):
            rows.append((f"g{g}", day, None, "AAA", "BBB", True, pid, name, False, out and pid == "1",
                         "Injury" if out and pid == "1" else None, mn, pts, reb, ast, 1, 10, 3, 2, 1, 0))
    con.executemany(f"INSERT INTO player_games VALUES ({','.join('?' * 21)})", rows)


def test_redistribution_out(con):
    _team(con)
    projs = redistribution.redistribute(con, "AAA", "Xavier Star", dt.date(2026, 12, 1), "out")
    by = {p.player: p for p in projs}
    assert set(by) == {"Yan Wing", "Zed Big", "Will Bench"}
    y = by["Yan Wing"]
    assert y.n_without == 6 and y.raw_delta["pts"] == pytest.approx(6.0, abs=0.5)
    # shrunk between raw (6) and prior
    assert min(y.raw_delta["pts"], y.prior_delta["pts"]) - 1e-9 <= y.delta["pts"] <= max(y.raw_delta["pts"],
                                                                                        y.prior_delta["pts"]) + 1e-9
    assert by["Yan Wing"].delta["pts"] > by["Zed Big"].delta["pts"] > 0
    assert y.projection["pts"] == pytest.approx(y.baseline["pts"] + y.delta["pts"])
    assert 0 < y.p_over("pts", 20.5) < 1 and y.p_over("pts", 10.5) > y.p_over("pts", 30.5)
    assert projs[0].player == "Yan Wing"  # sorted by |Δpts|


def test_redistribution_return_reverses(con):
    _team(con)
    projs = redistribution.redistribute(con, "AAA", "Xavier Star", dt.date(2026, 12, 1), "return")
    y = next(p for p in projs if p.player == "Yan Wing")
    assert y.projection["pts"] < y.baseline["pts"]


def test_redistribution_unknown_player(con):
    _team(con)
    assert redistribution.redistribute(con, "AAA", "Nobody", dt.date(2026, 12, 1)) == []


NOW = dt.datetime(2026, 12, 2, 17, 0, tzinfo=dt.UTC)
KEY = "nba:2026-12-02:AAA~BBB"


def _prop(book, sel, price, line, ts, part="Yan Wing", bid=None, ask=None):
    return PriceRow(ts=ts, source="file_inbox" if book == "retail" else book, book=book, sport="basketball",
                    league="nba", event_key=KEY, source_event_id="1", start_time=NOW + dt.timedelta(hours=7),
                    home="AAA", away="BBB", market="player_points", period="game", selection=sel, participant=part,
                    line=line, price_decimal=price, prob_bid=bid, prob_ask=ask,
                    price_kind="current" if book == "retail" else "live")


def test_process_change_paper_trades_and_latency(con):
    _team(con)
    am = odds.american_to_decimal
    before, after = NOW - dt.timedelta(minutes=20), NOW + dt.timedelta(minutes=25)
    db.insert_prices(con, [
        _prop("retail", "over", am(-110), 19.5, before), _prop("retail", "under", am(-110), 19.5, before),
        _prop("pinnacle", "over", am(-110), 19.5, before), _prop("pinnacle", "under", am(-110), 19.5, before),
        # Pinnacle moves 10 min after the news, retail only after 25 min
        _prop("pinnacle", "over", am(-110), 22.5, NOW + dt.timedelta(minutes=10)),
        _prop("pinnacle", "under", am(-110), 22.5, NOW + dt.timedelta(minutes=10)),
        _prop("retail", "over", am(-115), 22.5, after), _prop("retail", "under", am(-105), 22.5, after),
    ])
    con.execute(ni.DDL)
    ch = ni._change(con, NOW, "nba_report", dt.date(2026, 12, 2), "BBB@AAA", "AAA", "Xavier Star",
                    "Questionable", "Out", "Injury", "")
    cfg = config.Config()
    cfg.scan.enable_injury_latency = True  # retired by default (2026-12-25); this test covers the opt-in path
    alerts = injury.process_changes(con, [ch], cfg)
    assert len(alerts) == 1 and alerts[0]["direction"] == "out"
    yan = next(t for t in alerts[0]["teammates"] if t["player"] == "Yan Wing")
    v = next(p for p in yan["props"] if p["line"] == 19.5)
    assert v["book_stale"] is True and v["best_side"] == "over" and v["model_p_over"] > 0.6
    trade = con.execute("SELECT strategy, selection_code, line FROM paper_trades").fetchall()
    assert ("injury_latency", "over", 19.5) in trade
    assert "Out" in injury.to_markdown(alerts) and "pre-news price" in injury.to_markdown(alerts)
    n = injury.log_latency(con, now=NOW + dt.timedelta(hours=1))
    lat = dict(con.execute("SELECT book, latency_min FROM repricing_latency WHERE participant='Yan Wing'").fetchall())
    assert n >= 2 and math.isclose(lat["pinnacle"], 10) and math.isclose(lat["retail"], 25)


def test_settle_props_void_on_dnp(con):
    _team(con, n_games=2, x_out_from=1)  # game g1 on 2026-11-02: Xavier DNP
    for tid, part, line, side in (("a", "Xavier Star", 25.5, "over"), ("b", "Yan Wing", 20.5, "over"),
                                  ("c", "Yan Wing", 20.5, "under")):
        con.execute("""INSERT INTO paper_trades (trade_id, flagged_at, strategy, event_key, market, participant,
                       selection_code, line, price_taken, stake) VALUES (?, now(), 's', 'nba:2026-11-02:AAA~BBB',
                       'player_points', ?, ?, ?, 1.91, 5)""", [tid, part, side, line])
    assert injury.settle_props(con) == 3
    res = dict(con.execute("SELECT trade_id, result FROM paper_trades").fetchall())
    assert res == {"a": "void", "b": "win", "c": "loss"}  # Yan scored 24 in g1


def test_notes_inbox(con, tmp_path):
    (tmp_path / "n.json").write_text(json.dumps([{"ts": "2026-12-02T16:00:00Z", "team": "Pistons",
                                                  "player": "Casey Carver", "status": "out", "source": "beat"}]))
    ch = ni.import_notes(con, tmp_path)
    assert ch[0]["team_code"] == "DET" and ch[0]["new_status"] == "Out" and ch[0]["source"] == "note:beat"
    assert (tmp_path / "processed" / "n.json").exists()
