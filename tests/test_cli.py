import datetime as dt
import json

from typer.testing import CliRunner

from bk_lab import db, odds
from bk_lab.cli import app
from bk_lab.ingest.base import PriceRow


def test_fair_cli_json(tmp_path, monkeypatch):
    path = tmp_path / "t.duckdb"
    monkeypatch.setenv("BK_DB", str(path))
    now = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)
    start = now + dt.timedelta(hours=3)
    key = f"nba:{start.astimezone(dt.timezone(dt.timedelta(hours=-5))).date()}:DEN~PHI"

    def r(book, sel, price, kind="live"):
        return PriceRow(ts=now, source="espn" if book == "retail" else book, book=book, sport="basketball",
                        league="nba", event_key=key, source_event_id="1", start_time=start, home="PHI", away="DEN",
                        market="moneyline", period="game", selection=sel, price_decimal=price, price_kind=kind)

    con = db.connect(path)
    am = odds.american_to_decimal
    db.insert_prices(con, [r("pinnacle", "DEN", am(-150)), r("pinnacle", "PHI", am(140)),
                           r("retail", "PHI", am(160), "current"), r("retail", "DEN", am(-190), "current")])
    con.close()
    res = CliRunner().invoke(app, ["fair", "DEN~PHI", "-l", "nba", "--json"])
    assert res.exit_code == 0, res.output
    v = json.loads(res.output)[0]
    assert v["fair"][0]["label"] == "estimate"
    phi = next(d for d in v["retail_vs_fair"] if d["selection"] == "PHI")
    assert phi["edge"] > 0  # +160 vs a fair of ~+146


def test_cli_imports_in_fresh_process():
    """Catches circular imports that in-process test ordering can hide."""
    import subprocess
    import sys

    for mod in ("bk_lab.cli", "bk_lab.betlog", "bk_lab.books.file_inbox", "bk_lab.books.loader", "bk_lab.scan.edges", "bk_lab.clv.jobs"):
        r = subprocess.run([sys.executable, "-c", f"import {mod}"], check=False, capture_output=True, text=True)
        assert r.returncode == 0, f"{mod}: {r.stderr[-500:]}"
