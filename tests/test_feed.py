import datetime as dt
import json

import pytest
from test_injury import _prop, _team

from bk_lab import config, db, feed, odds
from bk_lab.clv import pipeline  # noqa: F401
from bk_lab.ingest import nba_injuries as ni
from bk_lab.ingest.base import PriceRow
from bk_lab.models import injury
from bk_lab.scan import boost as bst
from bk_lab.scan import edges

NOW = dt.datetime(2026, 12, 2, 20, 0, tzinfo=dt.UTC)
START = NOW + dt.timedelta(hours=4)
KEY = "nba:2026-12-02:DEN~PHI"


def r(book, market, sel, price, line=None, ts=NOW - dt.timedelta(minutes=2)):
    return PriceRow(ts=ts, source="file_inbox" if book == "retail" else book, book=book, sport="basketball",
                    league="nba", event_key=KEY, source_event_id="1", start_time=START, home="Philadelphia 76ers",
                    away="Denver Nuggets", market=market, period="game", selection=sel, line=line,
                    price_decimal=price, price_kind="current" if book == "retail" else "live")


def _seed_edge(con):
    am = odds.american_to_decimal
    db.insert_prices(con, [r("pinnacle", "moneyline", "DEN", am(-150)), r("pinnacle", "moneyline", "PHI", am(140)),
                           r("retail", "moneyline", "PHI", am(165)), r("retail", "moneyline", "DEN", am(-190))])
    cfg = config.Config()
    edges.record(con, edges.scan(con, cfg, NOW), cfg, NOW)


def test_empty_db_feed_is_valid(con, tmp_path):
    p = feed.write(con, tmp_path / "lab.json", config.Config(), NOW)
    doc = json.loads(p.read_text())
    assert doc["schemaVersion"] == 1 and doc["generatedAt"] == "2026-12-02T20:00:00Z"
    assert doc["suggestions"] == [] and doc["notes"]  # notes come from config/feed_notes.json
    assert feed.validate(doc) == []


def test_suggestion_live_then_gone(con, tmp_path):
    _seed_edge(con)
    doc = feed.build(con, config.Config(), NOW)
    s = doc["suggestions"][0]
    assert s["game"] == "DEN @ PHI" and s["selection"] == "PHI" and s["bookPrice"] == 165
    assert s["status"] == "live" and 5 <= s["stake"] <= 10 and s["evPct"] > 5 and s["fairPrice"] > 100
    assert s["startsAt"] == "2026-12-03T00:00:00Z" and "goneAt" not in s
    rs = s["reason"]
    assert rs["sharpBook"] == "pinnacle" and rs["sharpPrice"] == 140  # Pinnacle's PHI price at flag time
    assert rs["lineMovement"] == [{"at": "2026-12-02T19:58:00Z", "price": 165}] and "quality=sharp" in rs["notes"]
    # retail moves PHI to +140 -> gone at that time
    db.insert_prices(con, [r("retail", "moneyline", "PHI", odds.american_to_decimal(140),
                             ts=NOW + dt.timedelta(minutes=5))])
    s2 = feed.build(con, config.Config(), NOW + dt.timedelta(minutes=6))["suggestions"][0]
    assert s2["status"] == "gone" and s2["goneAt"] == "2026-12-02T20:05:00Z"
    assert [m["price"] for m in s2["reason"]["lineMovement"]] == [165, 140]
    # after tip-off: gone at start
    s3 = feed.build(con, config.Config(), START + dt.timedelta(minutes=1))["suggestions"][0]
    assert s3["status"] == "gone"
    assert feed.validate(feed.build(con, config.Config(), NOW)) == []


def test_stake_clamped_to_band(con):
    _seed_edge(con)
    con.execute("UPDATE paper_trades SET stake = 53")  # e.g. a flag sized under an old config
    assert feed.build(con, config.Config(), NOW)["suggestions"][0]["stake"] == 10


def test_boost_and_injury_sections(con):
    _seed_edge(con)
    ev = bst.evaluate(2.96, 0.30, [bst.Leg("DEN~PHI moneyline PHI", 0.32, "consensus sharp (exact)", event_key=KEY)], 25)
    from dataclasses import asdict
    con.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?)",
                ["boost_1", NOW, "boost", KEY, ev.ev_independent,
                 json.dumps(asdict(ev) | {"name": "30% NBA ML boost"}, default=str)])
    neg = bst.evaluate(2.0, 0.05, [bst.Leg("x", 0.4, event_key=KEY)])
    con.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?)",
                ["boost_2", NOW, "boost", KEY, neg.ev_independent, json.dumps(asdict(neg), default=str)])
    # injury: synthetic team AAA from test_injury, with retail repricing 25 min after the news
    _team(con)
    am = odds.american_to_decimal
    db.insert_prices(con, [_prop("retail", "over", am(-110), 19.5, NOW - dt.timedelta(minutes=20)),
                           _prop("retail", "under", am(-110), 19.5, NOW - dt.timedelta(minutes=20)),
                           _prop("retail", "over", am(-115), 22.5, NOW + dt.timedelta(minutes=25))])
    con.execute(ni.DDL)
    ch = ni._change(con, NOW, "nba_report", dt.date(2026, 12, 2), "BBB@AAA", "AAA", "Xavier Star",
                    None, "Out", "Injury", "")
    cfg = config.Config()
    cfg.scan.enable_injury_latency = True  # retired by default (2026-12-25); this test covers the opt-in path
    injury.process_changes(con, [ch], cfg)
    injury.log_latency(con, now=NOW + dt.timedelta(hours=1))
    doc = feed.build(con, cfg, NOW + dt.timedelta(hours=1))
    assert feed.validate(doc) == []
    assert [b["id"] for b in doc["boosts"]] == ["boost_1"]  # -EV boost excluded
    b = doc["boosts"][0]
    assert b["boostName"] == "30% NBA ML boost" and b["originalPrice"] == 196 and b["bookPrice"] > 196
    inj = doc["injuries"][0]
    assert inj["player"] == "Xavier Star" and inj["oldStatus"] == "Not listed" and inj["newStatus"] == "Out"
    yan = next(p for p in inj["props"] if p["market"] == "Yan Wing points")
    assert yan["bookPriceBefore"] == -110 and yan["repriced"] is True
    assert b["reason"]["sharpBook"] == "consensus" and "DEN~PHI moneyline PHI: fair 0.320" in b["reason"]["notes"]
    # two injury picks; take the one flagged on a pre-news retail price (live rows now rank ahead of gone ones)
    pick = next(x for x in doc["suggestions"]
                if x["strategy"] == "injury_latency" and "book_stale=True" in x["reason"]["notes"])
    assert pick["reason"]["injuryContext"].startswith("Xavier Star (AAA) Not listed → Out")
    assert "retail price predates the news" in pick["reason"]["injuryContext"]


def test_invalid_doc_is_never_written(con, tmp_path, monkeypatch):
    p = tmp_path / "lab.json"
    feed.write(con, p, config.Config(), NOW)
    before = p.read_text()
    monkeypatch.setattr(feed, "notes", lambda: [{"id": "x", "title": "t", "verdict": "maybe", "summary": "s",
                                                "date": "2026-12-02"}])
    with pytest.raises(feed.FeedError):
        feed.write(con, p, config.Config(), NOW + dt.timedelta(minutes=5))
    assert p.read_text() == before


def test_size_limit(con, tmp_path, monkeypatch):
    monkeypatch.setattr(feed, "MAX_BYTES", 100)
    with pytest.raises(feed.FeedError, match="bytes"):
        feed.write(con, tmp_path / "lab.json", config.Config(), NOW)


def test_clv_rows(con):
    con.execute("""INSERT INTO paper_trades (trade_id, flagged_at, strategy, event_key, market, selection_code,
                   price_taken, clv, close_quality) SELECT 't'||i, now(), 'edge_scan', 'e'||i, 'moneyline', 'X',
                   2.0, CASE WHEN i % 2 = 0 THEN 0.03 ELSE -0.01 END, 'sharp' FROM range(10) t(i)""")
    row = feed.clv_rows(con, NOW)[0]
    assert {k: row[k] for k in ("strategy", "n", "avgClvPct", "beatClosePct", "updatedAt")} == {
        "strategy": "edge_scan (paper)", "n": 10, "avgClvPct": 1.0, "beatClosePct": 50.0, "updatedAt": "2026-12-02T20:00:00Z"}
    # 95% CI: mean 1% +/- 1.96 * sd/sqrt(n); sd of five 3% and five -1% values = 2.108%
    half = 1.96 * 0.021082 / 10 ** 0.5 * 100
    assert row["ciLowPct"] == pytest.approx(1.0 - half, abs=0.01) and row["ciHighPct"] == pytest.approx(1.0 + half, abs=0.01)
    assert len(row["series"]) == 1 and row["series"][0]["n"] == 10 and row["series"][0]["avgClvPct"] == 1.0
    assert feed.validate({"schemaVersion": 1, "generatedAt": "2026-12-02T20:00:00Z", "clv": [row]}) == []


def test_clv_series_daily(con):
    con.execute("""INSERT INTO paper_trades (trade_id, flagged_at, strategy, event_key, market, selection_code,
                   price_taken, clv, close_quality) VALUES
                   ('a', '2026-11-30 18:00:00+00', 'edge_scan', 'e1', 'moneyline', 'X', 2.0, 0.02, 'sharp'),
                   ('b', '2026-12-01 18:00:00+00', 'edge_scan', 'e2', 'moneyline', 'X', 2.0, 0.04, 'sharp'),
                   ('c', '2026-12-01 19:00:00+00', 'edge_scan', 'e3', 'moneyline', 'X', 2.0, 0.00, 'exchange'),
                   ('d', '2026-12-01 19:00:00+00', 'edge_scan', 'e4', 'moneyline', 'X', 2.0, 0.50, 'thin')""")
    row = feed.clv_rows(con, NOW)[0]
    assert row["strategy"] == "edge_scan (paper)" and row["series"] == [{"date": "2026-11-30", "avgClvPct": 2.0, "n": 1},
                             {"date": "2026-12-01", "avgClvPct": 2.0, "n": 2}]  # thin close excluded


def _graded(con, table, strategy, clvs, extra_cols="", extra_vals=""):
    ts_col = "placed_at" if table == "bet_log" else "flagged_at"
    idc = "bet_id" if table == "bet_log" else "trade_id"
    mk = "" if table == "bet_log" else ", event_key, market, selection_code"
    mv = "" if table == "bet_log" else ", 'e'||i, 'moneyline', 'X'"
    con.execute(f"""INSERT INTO {table} ({idc}, {ts_col}, strategy, price_taken, clv, close_quality{mk}{extra_cols})
                    SELECT '{table[:2]}{strategy}'||i, TIMESTAMPTZ '2026-12-01 18:00:00+00', '{strategy}', 2.0,
                           [{",".join(map(str, clvs))}][i + 1], 'sharp'{mv}{extra_vals} FROM range({len(clvs)}) t(i)""")


def test_clv_kinds_never_mixed_and_flag_gating(con, tmp_path):
    from bk_lab.backtest import replay
    _graded(con, "paper_trades", "edge_scan", [0.02, 0.00, 0.01])
    _graded(con, "bet_log", "edge_scan", [-0.01, 0.03])
    con.execute(replay.DDL)
    con.execute("""INSERT INTO backtest_trades (run_id, trade_id, flagged_at, strategy, event_key, market,
                   selection_code, price_taken, clv, close_quality) VALUES
                   ('bt_old', 'o1', '2026-11-01 18:00:00+00', 'edge_scan', 'e', 'moneyline', 'X', 2.0, 0.5, 'sharp'),
                   ('bt_new', 'n1', '2026-12-01 18:00:00+00', 'edge_scan', 'e', 'moneyline', 'X', 2.0, 0.04, 'sharp'),
                   ('bt_new', 'n2', '2026-12-01 18:00:00+00', 'edge_scan', 'e', 'moneyline', 'X', 2.0, 0.00, 'sharp')""")
    cache = tmp_path / "backtest_clv.json"
    cache.write_text(json.dumps({"computed_at": "2026-12-02T09:00:00+00:00", "rows": [
        {"strategy": "edge_scan", "kind": "backtest", "n": 726, "avgClvPct": 1.35, "beatClosePct": 55.6,
         "ciLowPct": 0.28, "ciHighPct": 2.42, "series": [{"date": "2021-08-01", "avgClvPct": -0.73, "n": 14}],
         "source": "football-data"}]}))
    rows = feed.clv_rows(con, NOW, emit_kind=False, backtest_cache=cache)
    by = {r["strategy"]: r for r in rows}
    assert set(by) == {"edge_scan (live)", "edge_scan (paper)", "edge_scan_replay (backtest)", "edge_scan (backtest)"}
    assert by["edge_scan (paper)"]["n"] == 3 and by["edge_scan (live)"]["n"] == 2
    assert by["edge_scan_replay (backtest)"]["n"] == 2 and by["edge_scan_replay (backtest)"]["avgClvPct"] == 2.0
    assert by["edge_scan (backtest)"]["n"] == 726 and by["edge_scan (backtest)"]["updatedAt"] == "2026-12-02T09:00:00Z"
    assert "source" not in by["edge_scan (backtest)"] and all("kind" not in r for r in rows)
    assert feed.validate({"schemaVersion": 1, "generatedAt": "2026-12-02T20:00:00Z", "clv": rows}) == []
    on = feed.clv_rows(con, NOW, emit_kind=True, backtest_cache=cache)
    assert {(r["strategy"], r["kind"]) for r in on} == {("edge_scan", "live"), ("edge_scan", "paper"),
                                                        ("edge_scan_replay", "backtest"), ("edge_scan", "backtest")}
    assert feed.validate({"schemaVersion": 1, "generatedAt": "2026-12-02T20:00:00Z", "clv": on}) == []


def test_build_respects_config_flag(con, tmp_path):
    cfg = config.Config()
    cfg.db_path = tmp_path / "bk.duckdb"
    _graded(con, "paper_trades", "edge_scan", [0.02, 0.01])
    assert feed.build(con, cfg, NOW)["clv"][0]["strategy"] == "edge_scan (paper)"
    cfg.feed.emit_clv_kind = True
    row = feed.build(con, cfg, NOW)["clv"][0]
    assert row["strategy"] == "edge_scan" and row["kind"] == "paper"


def test_soccer_summary_row_from_opps():
    from test_backtests import CSV

    from bk_lab.backtest import retail_vs_sharp, summary
    opps = [o for o in retail_vs_sharp.opportunities(CSV, "E0", "2425", min_edge=-1)]
    row = summary.row_from_opps("edge_scan", opps, "test")
    assert row["kind"] == "backtest" and row["n"] == len(opps)
    assert row["series"][0]["date"] == "2025-01-01" and row["series"][0]["n"] == len(opps)
    assert row["ciLowPct"] <= row["avgClvPct"] <= row["ciHighPct"]


def _seed_tiers(con):
    am = odds.american_to_decimal
    db.insert_prices(con, [
        r("pinnacle", "moneyline", "DEN", am(-150)), r("pinnacle", "moneyline", "PHI", am(140)),
        r("pinnacle", "total", "over", am(-110), 228.0), r("pinnacle", "total", "under", am(-110), 228.0),
        r("pinnacle", "spread", "PHI", am(-110), 4.5), r("pinnacle", "spread", "DEN", am(-110), -4.5),
        r("retail", "moneyline", "PHI", am(165)),         # ~+9%
        r("retail", "spread", "PHI", am(108), 4.5),       # ~+3%
        r("retail", "total", "over", am(103), 228.0),     # ~+1.5% watch
    ])
    cfg = config.Config()
    flags, watch = edges.scan_tiers(con, cfg, NOW)
    edges.record(con, flags, cfg, NOW)
    edges.record_watch(con, watch)
    return cfg


def test_suggestions_ranked_by_ev_tier_gated(con):
    cfg = _seed_tiers(con)
    doc = feed.build(con, cfg, NOW)
    sug = doc["suggestions"]
    assert [s["market"] for s in sug] == ["moneyline", "spread"]  # flag off: edges only, best EV first
    assert sug[0]["evPct"] > sug[1]["evPct"] >= 2 and all("tier" not in s for s in sug)
    assert feed.validate(doc) == []
    cfg.feed.emit_tier = True
    doc = feed.build(con, cfg, NOW)
    got = [(s["market"], s["tier"], s["strategy"]) for s in doc["suggestions"]]
    assert got == [("moneyline", "edge", "edge_scan"), ("spread", "edge", "edge_scan"),
                   ("total", "watch", "edge_watch")]
    assert 1 <= doc["suggestions"][2]["evPct"] < 2 and feed.validate(doc) == []


def test_live_edges_rank_ahead_of_gone(con):
    cfg = _seed_tiers(con)
    # the moneyline edge disappears (retail moves PHI to +140); the smaller spread edge stays live
    db.insert_prices(con, [r("retail", "moneyline", "PHI", odds.american_to_decimal(140),
                             ts=NOW + dt.timedelta(minutes=1))])
    sug = feed.build(con, cfg, NOW + dt.timedelta(minutes=2))["suggestions"]
    assert [(s["market"], s["status"]) for s in sug] == [("spread", "live"), ("moneyline", "gone")]
