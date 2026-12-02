import datetime as dt

from conftest import TS, load

from bk_lab import db, snapshot
from bk_lab.ingest import pinnacle


def test_insert_roundtrip(con):
    rows = pinnacle.parse("nba", load("pinnacle_matchups.json"), load("pinnacle_markets.json"), TS)
    n = db.insert_prices(con, rows)
    assert n == len(rows) == con.execute("SELECT count(*) FROM odds_snapshots").fetchone()[0]
    ts = con.execute("SELECT min(ts) FROM odds_snapshots").fetchone()[0]
    assert ts.astimezone(dt.UTC) == TS


class _Fake:
    leagues = ("nba", "nhl")

    def __init__(self, fail_league=None):
        self.fail_league = fail_league

    def fetch(self, league, **kw):
        if league == self.fail_league:
            raise RuntimeError("boom")
        return pinnacle.parse("nba", load("pinnacle_matchups.json"), load("pinnacle_markets.json"), TS)


def test_snapshot_isolates_failures(con):
    factories = {"good": _Fake(), "bad": _Fake(fail_league="nba")}

    def factory(name):
        if name == "missing":
            raise KeyError("nope")
        return factories[name]

    res = snapshot.run(con, {"bad": ["nba", "nhl"], "good": ["nba"], "missing": ["nba"]}, factory)
    status = {(r.source, r.league): r.ok for r in res}
    assert status == {("bad", "nba"): False, ("bad", "nhl"): True, ("good", "nba"): True,
                      ("missing", "nba"): False}
    assert con.execute("SELECT count(*) FROM snapshot_runs WHERE NOT ok").fetchone()[0] == 2
    assert con.execute("SELECT count(*) FROM odds_snapshots").fetchone()[0] > 0
