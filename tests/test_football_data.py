import datetime as dt

import httpx
import pytest

from bk_lab.backtest import football_data as fd

HEADER = ("Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,PSH,PSD,PSA,P>2.5,P<2.5,"
          "PSCH,PSCD,PSCA,PC>2.5,PC<2.5,AHCh,PCAHH,PCAHA")
ROWS = [
    HEADER,
    "E0,16/08/2024,20:00,Man United,Fulham,1,0,H,1.6,4.2,5.25,1.9,2.0,1.66,4.2,5.4,1.93,1.97,-0.75,1.83,2.07",
    "E0,17/08/24,12:30,Ipswich,Liverpool,0,2,A,7.5,5.1,1.42,1.6,2.4,8.0,5.2,1.40,1.57,2.45,1.5,1.95,1.95",
    # no opening 1X2
    "E0,17/08/2024,15:00,Arsenal,Wolves,2,2,D,,,,1.5,2.6,1.25,6.5,12.0,1.50,2.65,-1.5,1.98,1.92",
    # unparseable opening away price
    "E0,17/08/2024,15:00,Everton,Brighton,0,3,A,2.9,3.4,abc,2.0,1.9,2.9,3.5,2.5,2.0,1.9,0,1.9,2.0",
    # closing away price below 1
    "E0,18/08/2024,16:30,Chelsea,Man City,0,2,A,4.5,4.2,1.7,1.7,2.2,4.6,4.0,0.9,1.7,2.2,0.5,1.9,2.0",
    # no result
    "E0,18/08/2024,16:30,Leicester,Spurs,,,,3.0,3.0,3.0,1.9,1.9,3.0,3.0,3.0,1.9,1.9,0.5,1.9,2.0",
    # zero-margin opening 1X2 is valid; negative-margin closing 1X2, O/U and AH are invalid
    "E0,19/08/2024,20:00,Bournemouth,Newcastle,1,1,D,3.0,3.0,3.0,2.2,2.2,2.9,3.1,3.1,2.1,2.1,0.5,2.2,2.2",
    ",,,,,,,,,,,,,,,,,,,,",
]
SAMPLE = "\ufeff" + "\n".join(ROWS)


def parse():
    return fd.parse_csv(SAMPLE.removeprefix("﻿"), "E0", "2425")


def test_parse_basic_fields():
    ms, st = parse()
    assert st.rows == 7 and st.kept == 6 and st.skipped_no_result == 1
    m = ms[0]
    assert m.date == dt.date(2024, 8, 16) and m.home == "Man United" and m.result == "H"
    assert m.open_1x2 == (1.6, 4.2, 5.25) and m.close_1x2 == (1.66, 4.2, 5.4)
    assert m.close_ou25 == (1.93, 1.97) and m.open_ou25 == (1.9, 2.0)
    assert m.close_ah == (-0.75, 1.83, 2.07)
    assert m.result_index == 0 and not m.over25
    assert m.match_id == "E0:2024-08-16:Man United-Fulham"
    assert ms[1].date == dt.date(2024, 8, 17)  # two-digit year
    assert ms[1].result_index == 2 and not ms[1].over25
    assert ms[2].over25


def test_parse_counts_missing_and_invalid():
    ms, st = parse()
    assert ms[2].open_1x2 is None and ms[2].close_1x2 is not None
    assert ms[3].open_1x2 is None
    assert ms[4].close_1x2 is None
    assert ms[5].open_1x2 == (3.0, 3.0, 3.0) and ms[5].close_1x2 is None
    assert st.missing["open_1x2"] == 1
    assert st.invalid["open_1x2"] == 1
    assert st.invalid["close_1x2"] == 2
    assert ms[5].open_ou25 is None and st.invalid["open_ou25"] == 1
    assert ms[5].close_ah is None and st.invalid["close_ah"] == 1


def test_ah_outcome_only_half_lines():
    ms, _ = parse()
    assert ms[0].ah_outcome() is None  # -0.75 quarter line
    assert ms[1].ah_outcome() == 1  # Ipswich +1.5 lost 0-2 -> away covers
    assert ms[2].ah_outcome() == 1  # Arsenal -1.5 drew 2-2
    assert ms[3].ah_outcome() is None  # level ball (0) can push
    assert ms[4].ah_outcome() == 1  # Chelsea +0.5 lost 0-2


def test_decode_handles_bom_and_latin1():
    assert fd._decode("﻿Div".encode()) == "Div"
    assert fd._decode("Mönchengladbach".encode("latin-1")) == "Mönchengladbach"


def _transport(calls, status=200):
    def handler(request):
        calls.append(request)
        return httpx.Response(status, content=SAMPLE.encode("utf-8"))
    return httpx.MockTransport(handler)


def test_download_caches_and_never_refetches(tmp_path):
    calls = []
    client = httpx.Client(transport=_transport(calls))
    p1 = fd.download("E0", "2425", cache_dir=tmp_path, client=client, sleep=lambda s: None)
    p2 = fd.download("E0", "2425", cache_dir=tmp_path, client=client, sleep=lambda s: None)
    assert p1 == p2 == tmp_path / "2425" / "E0.csv"
    assert len(calls) == 1
    assert str(calls[0].url) == "https://www.football-data.co.uk/mmz4281/2425/E0.csv"
    assert calls[0].headers["User-Agent"].startswith("bk-lab-research")
    ms, st = fd.load_file(p1, "E0", "2425")
    assert st.kept == 6 and ms[0].home == "Man United"


def test_download_backs_off_then_raises(tmp_path):
    calls, sleeps = [], []
    client = httpx.Client(transport=_transport(calls, status=429))
    with pytest.raises(httpx.HTTPStatusError):
        fd.download("E0", "2425", cache_dir=tmp_path, client=client, sleep=sleeps.append)
    assert len(calls) == 4 and sleeps == [5.0, 10.0, 20.0]
    assert not (tmp_path / "2425" / "E0.csv").exists()


def test_load_all_offline(tmp_path):
    (tmp_path / "2425").mkdir()
    (tmp_path / "2425" / "E0.csv").write_text(SAMPLE, encoding="utf-8")
    ms, st = fd.load_all(["E0", "D1"], ["2425"], cache_dir=tmp_path, download_missing=False)
    assert len(ms) == 6 and st.kept == 6
