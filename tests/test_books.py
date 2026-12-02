import datetime as dt
import json

import pytest

from bk_lab import config
from bk_lab.books import loader
from bk_lab.books.base import SportsbookAdapter
from bk_lab.books.file_inbox import FileInboxBook, normalize_market, parse_records

NOW = dt.datetime(2026, 12, 2, 20, 0, tzinfo=dt.UTC)


def _parse(recs):
    return parse_records(recs, NOW, "somebook", "test_src")


def test_wide_format_props_alts_team_totals():
    rows, errs = _parse([
        {"league": "nba", "game": "Nuggets @ 76ers", "type": "Pts+Reb+Ast", "side": "O", "player": "Nikola Jokić",
         "points": "48.5", "price": "-120", "start": "2026-12-03T00:10:00Z"},
        {"league": "nba", "event": "DEN @ PHI", "market": "alt_spread", "selection": "PHI", "line": "+9.5",
         "odds": "-250"},
        {"league": "nba", "event": "DEN @ PHI", "market": "spread", "selection": "DEN", "line": "-12.5",
         "odds": "+300", "alt": "true", "period": "1st half"},
        {"league": "nba", "event": "DEN @ PHI", "market": "team_total", "selection": "under", "team": "Denver",
         "line": "117.5", "odds": "1.87"},
        {"league": "nhl", "away": "Bruins", "home": "Rangers", "market": "sog", "selection": "over",
         "participant": "David Pastrnak", "line": "3.5", "odds": "+105", "period": "game"},
        {"league": "nba", "event": "DEN @ PHI", "market": "alt_total", "selection": "over", "line": "240.5",
         "odds": "+210"},
    ])
    assert errs == []
    pra, alt, alt1h, tt, sog, at = rows
    assert (pra.market, pra.selection, pra.participant, pra.line) == ("player_pra", "over", "Nikola Jokić", 48.5)
    assert pra.event_key == "nba:2026-12-02:DEN~PHI" and pra.start_time is not None
    assert pra.book == "somebook" and pra.source == "test_src" and not pra.is_alternate
    assert (alt.market, alt.selection, alt.line, alt.is_alternate) == ("spread", "PHI", 9.5, True)
    assert (alt1h.period, alt1h.is_alternate, alt1h.line) == ("1h", True, -12.5)
    assert (tt.market, tt.participant, tt.selection, round(tt.price_decimal, 2)) == ("team_total", "DEN", "under", 1.87)
    assert sog.market == "player_shots_on_goal" and sog.sport == "hockey"
    assert at.market == "total" and at.is_alternate


def test_bad_records_are_reported_not_fatal():
    rows, errs = _parse([
        {"league": "nba", "event": "DEN @ PHI", "market": "points", "selection": "over", "line": "20.5",
         "odds": "-110"},  # no player
        {"league": "nba", "event": "DEN @ PHI", "market": "spread", "selection": "PHI", "odds": "-110"},  # no line
        {"league": "nba", "event": "DEN @ PHI", "market": "corners", "selection": "over", "line": "9", "odds": "2"},
        {"league": "nba", "event": "DEN @ PHI", "market": "ml", "selection": "PHI", "odds": "+150",
         "period": "overtime"},
        {"league": "nba", "event": "DEN @ PHI", "market": "ml", "selection": "PHI", "odds": "+150"},
    ])
    assert len(rows) == 1 and len(errs) == 4
    assert rows[0].line is None and rows[0].market == "moneyline"


def test_normalize_market():
    assert normalize_market("Alternate Total") == ("total", True)
    assert normalize_market("player_rebounds") == ("player_rebounds", False)
    assert normalize_market("3PM") == ("player_threes", False)
    with pytest.raises(ValueError):
        normalize_market("winning margin")


def test_file_inbox_reads_csv_json_jsonl_and_moves(tmp_path):
    inbox = tmp_path / "box"
    inbox.mkdir()
    rec = {"league": "nba", "event": "DEN @ PHI", "market": "ml", "selection": "PHI", "odds": "+170",
           "date": "2026-12-02"}
    (inbox / "a.json").write_text(json.dumps({"rows": [rec]}))
    (inbox / "b.jsonl").write_text(json.dumps(rec) + "\n" + json.dumps({**rec, "league": "nhl"}) + "\n")
    (inbox / "c.csv").write_text("league,event,market,selection,odds\nnba,DEN @ PHI,ml,DEN,-200\n")
    (inbox / "bad.json").write_text("{not json")
    (inbox / "notes.txt").write_text("ignored")
    bk = FileInboxBook("x", book="somebook", inbox=inbox)
    assert isinstance(bk, SportsbookAdapter)
    rows = bk.fetch_board(["nba"])
    assert len(rows) == 3 and {r.book for r in rows} == {"somebook"} and {r.source for r in rows} == {"x"}
    assert sorted(p.name for p in (inbox / "processed").iterdir()) == ["a.json", "b.jsonl", "c.csv"]
    assert (inbox / "bad.json").exists() and any("bad.json" in e for e in bk.errors)
    assert bk.fetch_board(None) == []


def test_file_inbox_needs_book():
    with pytest.raises(ValueError):
        FileInboxBook("x")


def test_loader_builtin_default_and_plugin(tmp_path, monkeypatch):
    books = loader.load_books(config.Config())  # no [books] -> default retail file inbox
    assert list(books) == ["retail_inbox"] and books["retail_inbox"].book == "retail"
    # a plugin loaded by "module:Class" from an arbitrary path (stands in for private/<module>.py)
    (tmp_path / "fakebook_plugin.py").write_text(
        "class Board:\n"
        "    def __init__(self, name, book, region='x'):\n"
        "        self.name, self.book, self.region = name, book, region\n"
        "    def fetch_board(self, leagues=None):\n"
        "        return []\n"
        "class NotABook:\n"
        "    def __init__(self, name):\n"
        "        self.name = name\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    cfg = config.Config(books={"fb": {"adapter": "fakebook_plugin:Board", "book": "fakebook", "region": "nj"},
                               "off": {"adapter": "fakebook_plugin:Board", "book": "z", "enabled": False}})
    got = loader.load_books(cfg)
    assert list(got) == ["fb"] and got["fb"].region == "nj" and got["fb"].fetch_board(None) == []
    with pytest.raises(TypeError):
        loader.load_book("bad", {"adapter": "fakebook_plugin:NotABook"})
    with pytest.raises(ValueError):
        loader.load_book("bad", {"adapter": "no_colon_here"})


def test_core_never_imports_book_plugins():
    """Core modules must not import private/ plugins or any book-specific module directly."""
    import pathlib
    import re

    src = pathlib.Path(__file__).parents[1] / "src" / "bk_lab"
    bad = [str(p) for p in src.rglob("*.py")
           if re.search(r"^\s*(from|import)\s+private\b", p.read_text(), re.MULTILINE)]
    assert bad == []


def test_stale_files_skipped_and_coverage_logged(tmp_path):
    inbox = tmp_path / "box"
    inbox.mkdir()
    base = {"league": "nba", "event": "DEN @ PHI", "date": "2026-12-02"}
    fresh = [{**base, "market": "points", "selection": "over", "line": "26.5", "player": "Nikola Jokic",
              "odds": "-115", "ts": "2026-12-02T19:55:00Z", "source": "web_loggedout"},
             {**base, "market": "alt_total", "selection": "under", "line": "221.5", "odds": "+180",
              "ts": "2026-12-02T19:50:00Z"},
             {**base, "market": "team_total", "selection": "over", "team": "PHI", "line": "112.5", "odds": "-110",
              "ts": "2026-12-02T19:50:00Z"},
             {**base, "market": "ml", "selection": "PHI", "odds": "+160", "ts": "2026-12-02T19:50:00Z"}]
    (inbox / "fresh.json").write_text(json.dumps(fresh))
    old = [{**base, "market": "ml", "selection": "PHI", "odds": "+160", "ts": "2026-12-02T19:30:00Z"}]
    (inbox / "old.json").write_text(json.dumps(old))
    bk = FileInboxBook("retail_inbox", book="somebook", inbox=inbox, source="file_inbox", max_age_min=20)
    rows = bk.fetch_board(None, now=NOW)
    assert len(rows) == 4
    assert [r.source for r in rows] == ["web_loggedout", "file_inbox", "file_inbox", "file_inbox"]  # per-record override
    assert (inbox / "stale" / "old.json").exists() and (inbox / "processed" / "fresh.json").exists()
    cov = {c["file"]: c for c in bk.coverage}
    assert cov["old.json"]["status"] == "stale" and cov["old.json"]["age_min"] == 30.0
    f = cov["fresh.json"]
    assert f["status"] == "imported" and f["age_min"] == 5.0 and f["events"] == 1
    assert f["by_league"] == {"nba": {"props": 1, "alts": 1, "team_totals": 1, "main": 1}}
    assert f["sources"] == ["file_inbox", "web_loggedout"]  # sorted


def test_file_without_ts_uses_mtime_for_staleness(tmp_path):
    import os

    inbox = tmp_path / "box"
    inbox.mkdir()
    p = inbox / "a.csv"
    p.write_text("league,event,market,selection,odds\nnba,DEN @ PHI,ml,DEN,-200\n")
    t = (NOW - dt.timedelta(minutes=45)).timestamp()
    os.utime(p, (t, t))
    bk = FileInboxBook("x", book="b", inbox=inbox, max_age_min=20)
    assert bk.fetch_board(None, now=NOW) == [] and bk.coverage[0]["status"] == "stale"


def test_sample_adapter_serves_bundled_board():
    from bk_lab.books.loader import load_book
    ad = load_book("sample", {"adapter": "sample", "book": "retail"})
    rows = ad.fetch_board(["nba"])
    assert rows and all(r.book == "retail" and r.source == "sample" for r in rows)
    assert ad.fetch_board(["epl"]) == []
