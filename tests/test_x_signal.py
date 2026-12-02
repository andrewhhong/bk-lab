import datetime as dt
import json

import pytest
from test_injury import NOW, _prop, _team

from bk_lab import db, odds
from bk_lab.ingest import nba_injuries as ni
from bk_lab.models import x_signal as xs


def sid(t: dt.datetime) -> str:
    """X snowflake id for a timestamp (time bits only)."""
    return str((int(t.timestamp() * 1000) - xs.TWITTER_EPOCH_MS) << 22)


SOURCES = {"aaabeat": xs.Source("AAAbeat", "beat", "AAA", 100, True),
           "insider": xs.Source("Insider", "national", None, 1, True)}


def test_snowflake_and_cents():
    t = dt.datetime(2026, 12, 2, 17, 0, 0, 123000, tzinfo=dt.UTC)
    assert xs.snowflake_time(sid(t)) == t
    assert xs.snowflake_time("1999") is not None and xs.snowflake_time("x") is None
    assert xs.american_cents(-110, -130) == 20
    assert xs.american_cents(105, -105) == 10
    assert xs.american_cents(150, 120) == 30


@pytest.mark.parametrize("text,status", [
    ("Xavier Star (ankle) will not play tonight vs BBB.", "out"),
    ("Xavier Star has been downgraded to out.", "out"),
    ("Star is doubtful for Wednesday.", "doubtful"),
    ("Xavier Star is a game-time decision", "questionable"),
    ("Xavier Star upgraded to available, will play.", "available"),
    ("Yan Wing will start in place of Star.", "starting"),
    ("Great win tonight!", None),
])
def test_classify(text, status):
    assert xs.classify(text) == status


def _write(inbox, posts):
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "drop1.jsonl").write_text("\n".join(json.dumps(p) for p in posts) + "\n")


def test_ingest_credibility_and_time_checks(con, tmp_path):
    inbox = tmp_path / "x_inbox"
    t = NOW
    _write(inbox, [
        {"id": sid(t), "author": "@AAAbeat", "created_at": "2026-12-02T17:00:00Z", "text": "x", "url": "u"},
        {"id": sid(t), "author": "AAAbeat", "created_at": "2026-12-02T17:00:00Z", "text": "dup", "url": "u"},
        {"id": sid(t + dt.timedelta(seconds=1)), "author": "randomtout", "created_at": "2026-12-02T17:00:01Z",
         "text": "LOCK OF THE DAY", "url": "u"},
        {"id": sid(t + dt.timedelta(seconds=2)), "author": "Insider", "created_at": "2026-12-02T18:00:00Z",
         "text": "y", "url": "u"},
        "not json",
    ])
    (inbox / "drop1.jsonl").write_text((inbox / "drop1.jsonl").read_text().replace('"not json"', "{bad"))
    n, errs = xs.ingest(con, inbox, SOURCES)
    assert n == 3
    assert any("differs from id time" in e for e in errs) and any(":5:" in e for e in errs)
    cred = dict(con.execute("SELECT author, credible FROM x_posts").fetchall())
    assert cred == {"AAAbeat": True, "randomtout": False, "Insider": True}
    tier = con.execute("SELECT tier, team_code FROM x_posts WHERE author='AAAbeat'").fetchone()
    assert tier == ("beat", "AAA")
    assert (inbox / "processed" / "drop1.jsonl").exists()


def test_find_players_full_and_last_name(con):
    _team(con)
    ros = xs.roster(con, dt.date(2026, 12, 2))
    assert ros["xavier star"] == ("Xavier Star", "AAA")
    got = xs.find_players("Star (ankle) is out. Wing will start.", ros, "AAA")
    assert {g[0] for g in got} == {"Xavier Star", "Yan Wing"}
    assert xs.find_players("Star (ankle) is out.", ros, None) == []  # bare last name needs the author's team
    assert [g[0] for g in xs.find_players("Xavier Star is out", ros, None)] == ["Xavier Star"]


def test_end_to_end_lead_vs_official_and_retail(con, tmp_path):
    _team(con)
    am = odds.american_to_decimal
    t0 = NOW
    db.insert_prices(con, [
        _prop("retail", "over", am(-110), 19.5, t0 - dt.timedelta(minutes=20)),
        _prop("retail", "over", am(-110), 19.5, t0 + dt.timedelta(minutes=10)),   # still unchanged
        _prop("retail", "over", am(-115), 22.5, t0 + dt.timedelta(minutes=25)),   # retail reprices
        _prop("pinnacle", "over", am(-110), 19.5, t0 - dt.timedelta(minutes=20)),
        _prop("pinnacle", "over", am(-130), 19.5, t0 + dt.timedelta(minutes=5)),      # sharp moves 20 cents first
    ])
    con.execute(ni.DDL)
    ni._change(con, t0 + dt.timedelta(minutes=20), "nba_report", dt.date(2026, 12, 2), "BBB@AAA", "AAA",
               "Xavier Star", "Questionable", "Out", "Injury", "")
    inbox = tmp_path / "x_inbox"
    _write(inbox, [{"id": sid(t0), "author": "AAAbeat", "created_at": "2026-12-02T17:00:00Z",
                    "text": "Xavier Star (ankle) will not play tonight, per source.", "url": "https://x.com/a/1",
                    "seen_at": "2026-12-02T17:03:00Z"}])
    xs.ingest(con, inbox, SOURCES)
    assert xs.parse_posts(con) == 1
    m = con.execute("SELECT player, status, lead_vs_official_min, already_known FROM x_mentions").fetchone()
    assert m == ("Xavier Star", "out", 20.0, False)
    assert xs.measure_moves(con) > 0
    ev = {r[0]: r[1:] for r in con.execute(
        """SELECT book, lead_min_lo, lead_min_hi, cents, line_delta FROM x_signal_events
           WHERE participant = 'Yan Wing' AND market = 'player_points'""").fetchall()}
    assert ev["retail"] == (10.0, 25.0, 5.0, 3.0)   # moved between +10 and +25 min; line +3, 5 cents
    assert ev["pinnacle"] == (0.0, 5.0, 20.0, 0.0)
    s = xs.summarize(con)
    assert s["vs_official"] == {"n": 1, "median_lead_min": 20.0, "share_x_first": 1.0}
    assert s["pm_read_lag"] == {"n": 1, "median_min": 3.0}
    assert s["retail"]["moved"] == 1 and s["retail"]["median_lead_hi_min"] == 25.0
    assert s["retail"]["share_unmoved_at_5min"] == 1.0


def test_already_known_is_not_news(con, tmp_path):
    _team(con)
    con.execute(ni.DDL)
    t_rep = NOW - dt.timedelta(hours=1)
    con.execute("INSERT INTO injury_reports VALUES (?,?,?,?,?,?,?,?,?,?)",
                [t_rep, dt.date(2026, 12, 2), "07:00 (ET)", "BBB@AAA", "AAA Team", "AAA", "Xavier Star", "Out",
                 "Injury", t_rep])
    inbox = tmp_path / "x_inbox"
    _write(inbox, [{"id": sid(NOW), "author": "AAAbeat", "created_at": "2026-12-02T17:00:00Z",
                    "text": "Xavier Star is out tonight.", "url": "u"}])
    xs.ingest(con, inbox, SOURCES)
    xs.parse_posts(con)
    assert con.execute("SELECT already_known, prior_report_status FROM x_mentions").fetchone() == (True, "Out")
    assert xs.measure_moves(con) == 0  # known news isn't measured


def test_non_credible_posts_ignored(con, tmp_path):
    _team(con)
    inbox = tmp_path / "x_inbox"
    _write(inbox, [{"id": sid(NOW), "author": "randomtout", "created_at": "2026-12-02T17:00:00Z",
                    "text": "Xavier Star OUT tonight!!! tail me", "url": "u"}])
    xs.ingest(con, inbox, SOURCES)
    assert xs.parse_posts(con) == 0


def test_config_sources_and_budget():
    src = xs.load_sources()
    assert "shamscharania" in src and src["shamscharania"].tier == "national"
    assert "underdognba" not in src and "underdog__nba" not in src  # disabled: DFS-operator relay
    teams = {s.team for s in src.values() if s.team}
    assert len(teams) == 30 and all(s.verified for s in src.values())  # operator confirmed all on X (2026-12-02)
    assert sum(1 for s in src.values() if s.tier == "official") == 30 and sum(
        1 for s in src.values() if s.tier == "beat") == 30
    # operator corrections: UTA/NOP beats replaced; MIL beat kept but not polled (abandoned X), secondary added
    assert src["shre98"].team == "UTA" and src["jim_eichenhofer"].confidence == "medium"
    assert "nbasarah" not in src and "rodwalkernola" not in src
    assert src["jimowczarski"].poll is False and src["fmaddennba"].tier == "secondary"
    polled = xs.poll_handles(src, ["MIL"])
    assert "JimOwczarski" not in polled and "fmaddenNBA" in polled and polled[0] == "ShamsCharania"
    p10 = xs.budget_plan(10)
    assert p10["fits"] and p10["live_total"] <= 1000 and p10["peak_reads_per_min"] <= 30


ROS = {k: (n, t) for k, n, t in [
    ("stephen curry", "Stephen Curry", "GSW"), ("brandin podziemski", "Brandin Podziemski", "GSW"),
    ("al horford", "Al Horford", "GSW"), ("duncan robinson", "Duncan Robinson", "DET"),
    ("kevin huerter", "Kevin Huerter", "DET"), ("paul reed", "Paul Reed", "DET"), ("daniss jenkins", "Daniss Jenkins", "DET"),
    ("ausar thompson", "Ausar Thompson", "DET"), ("john collins", "John Collins", "DET"),
    ("aaron nesmith", "Aaron Nesmith", "IND"), ("obi toppin", "Obi Toppin", "IND"),
    ("tyrese haliburton", "Tyrese Haliburton", "IND"), ("jamal murray", "Jamal Murray", "DEN"),
    ("aaron gordon", "Aaron Gordon", "DEN"), ("christian braun", "Christian Braun", "DEN"),
    ("victor wembanyama", "Victor Wembanyama", "SAS"), ("deaaron fox", "De'Aaron Fox", "SAS"),
    ("tre jones", "Tre Jones", "CHI"), ("josh giddey", "Josh Giddey", "CHI"),
    ("luka doncic", "Luka Doncic", "LAL"), ("austin reaves", "Austin Reaves", "LAL")]}


def _st(text, hint=None):
    return {n: s for n, _, _, s in xs.extract_mentions(text, ROS, hint)}


@pytest.mark.parametrize("text,hint,expected", [
    ("Steph Curry officially ruled out tonight in Phoenix. Brandin Podziemski said earlier he will not play.", "GSW",
     {"Stephen Curry": "out", "Brandin Podziemski": "out"}),
    (("Duncan Robinson is back and will start tonight. Kevin Huerter and Paul Reed are out.\n"
     "Jenkins-Joe-Robinson-Thompson-Collins"), "DET",
     {"Duncan Robinson": "starting", "Kevin Huerter": "out", "Paul Reed": "out"}),
    (("Injury Report for tomorrow: Aaron Nesmith - Probable (left hamstring strain) Obi Toppin - Probable "
     "(left hand sprain) Tyrese Haliburton - Questionable (left hamstring)"), "IND",
     {"Aaron Nesmith": "available", "Obi Toppin": "available", "Tyrese Haliburton": "questionable"}),
    (("Injury Report ahead of tonight's game: QUESTIONABLE: Jamal Murray (Left Knee Injury Management) "
     "Aaron Gordon (Right Hamstring)"), "DEN", {"Jamal Murray": "questionable", "Aaron Gordon": "questionable"}),
    ("No Victor Wembanyama or De'Aaron Fox tonight in Sacramento, per source.", "SAS",
     {"Victor Wembanyama": "out", "De'Aaron Fox": "out"}),
    ("Tre Jones enters the starting lineup tonight in place of Josh Giddey (OUT tonight - right ankle soreness).",
     "CHI", {"Tre Jones": "starting", "Josh Giddey": "out"}),
    (("Luka Dončić is off the Lakers' injury report -- indicating he will play tonight -- but Austin Reaves is "
     "listed as out."), None, {"Luka Doncic": "available", "Austin Reaves": "out"}),
    ("Raptors turn it over out of a timeout and Murray finds Braun running out for a fast-break dunk.", "DEN", {}),
])
def test_scoped_status_extraction(text, hint, expected):
    assert _st(text, hint) == expected
