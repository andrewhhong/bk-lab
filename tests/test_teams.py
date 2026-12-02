import datetime as dt

from bk_lab import teams
from bk_lab.ingest.base import event_key, parse_ts


def test_aliases_converge():
    for n in ["Los Angeles Clippers", "LA Clippers", "Clippers", "LAC", "Los Angeles C"]:
        assert teams.canon("nba", n) == "LAC"
    assert teams.canon("nba", "76ers") == teams.canon("nba", "PHI") == "PHI"
    assert teams.canon("nhl", "Montréal Canadiens") == "MTL"
    assert teams.canon("nhl", "TB") == "TBL"


def test_unknown_league_slug():
    assert teams.canon("liiga", "Kärpät Oulu") == "karpat-oulu"


def test_event_key_order_independent_and_et_date():
    t = parse_ts("2026-12-03T03:40:00Z")  # 22:40 ET on Dec 2
    k1 = event_key("nba", t, "Los Angeles Clippers", "Minnesota Timberwolves")
    k2 = event_key("nba", dt.date(2026, 12, 2), "Wolves", "Clippers")
    assert k1 == k2 == "nba:2026-12-02:LAC~MIN"


def test_parse_ts_variants():
    a = parse_ts("2026-12-03T00:00Z")
    b = parse_ts("2026-12-03 00:00:00+00")
    assert a == b and a.tzinfo is not None
