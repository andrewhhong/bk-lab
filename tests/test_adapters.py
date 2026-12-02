import collections
import datetime as dt
import math

from conftest import TS, load

from bk_lab import odds, teams
from bk_lab.ingest import espn, kalshi, pinnacle, polymarket


def test_pinnacle_parse():
    rows = pinnacle.parse("nba", load("pinnacle_matchups.json"), load("pinnacle_markets.json"), TS)
    assert rows
    assert all(r.price_decimal > 1 and r.book == "pinnacle" for r in rows)
    ml = [r for r in rows if r.market == "moneyline" and r.period == "game"]
    by_ev = collections.defaultdict(list)
    for r in ml:
        by_ev[r.event_key].append(r)
    for rs in by_ev.values():
        assert len(rs) == 2
        assert {r.selection for r in rs} <= set(teams.NBA)
        vig = odds.overround([r.price_decimal for r in rs])
        assert 0 < vig < 0.08  # Pinnacle margins are small
    spreads = [r for r in rows if r.market == "spread" and not r.is_alternate and r.period == "game"]
    # the two sides of a spread have opposite lines
    pairs = collections.defaultdict(list)
    for r in spreads:
        pairs[(r.event_key, r.source_market_id)].append(r.line)
    assert all(math.isclose(a, -b) for a, b in (v for v in pairs.values() if len(v) == 2))
    props = [r for r in rows if r.market.startswith("player_")]
    assert props and all(r.selection in ("over", "under") and r.participant and " Total" not in r.participant
                         for r in props)


def test_pinnacle_drops_started_games():
    late = dt.datetime(2026, 12, 4, tzinfo=dt.UTC)
    assert pinnacle.parse("nba", load("pinnacle_matchups.json"), load("pinnacle_markets.json"), late) == []


def test_kalshi_ticker_date():
    assert kalshi.ticker_date("KXNBAGAME-26DEC02DENPHI") == dt.date(2026, 12, 2)
    assert kalshi.ticker_date("garbage") is None


def test_kalshi_parse_all_series():
    data = load("kalshi_events.json")
    game = kalshi.parse("nba", "KXNBAGAME", data["KXNBAGAME"], TS)
    assert {r.selection for r in game} == {"DEN", "PHI"}
    assert all(r.event_key == "nba:2026-12-02:DEN~PHI" for r in game)
    for r in game:
        if r.prob_ask:
            assert math.isclose(r.price_decimal, 1 / r.prob_ask)
            assert r.prob_bid is None or r.prob_bid <= r.prob_ask
    spread = kalshi.parse("nba", "KXNBASPREAD", data["KXNBASPREAD"], TS)
    yes = [r for r in spread if r.selection == "PHI"]
    no = [r for r in spread if r.selection == "DEN"]
    assert yes and no and all(r.line < 0 for r in yes) and all(r.line > 0 for r in no)
    total = kalshi.parse("nba", "KXNBATOTAL", data["KXNBATOTAL"], TS)
    assert {r.selection for r in total} == {"over", "under"}
    pts = kalshi.parse("nba", "KXNBAPTS", data["KXNBAPTS"], TS)
    assert pts[0].participant == "Alex Example" and pts[0].line == 9.5 and pts[0].market == "player_points"


def test_polymarket_parse():
    rows = polymarket.parse("nba", load("polymarket_events.json"), TS)
    markets = {(r.market, r.period) for r in rows}
    assert ("moneyline", "game") in markets and ("spread", "game") in markets
    assert ("player_points", "game") in markets and ("total", "q1") in markets
    assert not any(r.market == "basketball_odd_even" for r in rows)
    ml = [r for r in rows if r.market == "moneyline"]
    assert {r.selection for r in ml} == {"MEM", "DET"}
    a, b = ml
    # complement quotes: bid0 + ask1 == 1
    assert math.isclose(a.prob_bid + b.prob_ask, 1)
    sp = [r for r in rows if r.market == "spread" and r.period == "game"]
    assert math.isclose(sp[0].line, -sp[1].line)
    assert all(r.event_key == "nba:2026-12-02:DET~MEM" for r in rows)


def test_espn_events_and_retail_odds():
    data = load("espn_nba.json")
    evs = espn.parse_events("nba", data, TS)
    assert evs[0].home_code == "DET" and evs[0].away_code == "MEM" and evs[0].state == "pre"
    rows = espn.parse_odds("nba", data, TS)
    assert rows and all(r.book == "retail" for r in rows)
    kinds = {r.price_kind for r in rows}
    assert kinds == {"open", "current"}
    det_ml = [r for r in rows if r.market == "moneyline" and r.selection == "DET" and r.price_kind == "current"]
    assert math.isclose(det_ml[0].price_decimal, odds.american_to_decimal(-240))
    tot = [r for r in rows if r.market == "total" and r.price_kind == "current" and r.home == evs[0].home]
    assert {r.line for r in tot} == {218.5}


def test_espn_soccer_draw():
    rows = espn.parse_odds("epl", load("espn_epl.json"), TS)
    assert any(r.selection == "draw" for r in rows)


def test_polymarket_soccer_title_suffix_and_yes_no_moneyline():
    ev = {"id": "1", "title": "Arsenal FC vs. Brentford FC - More Markets", "endDate": "2026-12-02T20:00:00Z",
          "markets": [{"id": "m1", "sportsMarketType": "moneyline", "outcomes": '["Yes", "No"]',
                       "bestBid": 0.6, "bestAsk": 0.62, "question": "Will Arsenal FC win?"},
                      {"id": "m2", "sportsMarketType": "totals", "outcomes": '["Over", "Under"]', "line": 2.5,
                       "bestBid": 0.5, "bestAsk": 0.52, "question": "O/U 2.5"}]}
    rows = polymarket.parse("epl", [ev], TS)
    assert {r.market for r in rows} == {"total"}
    assert rows[0].event_key == "epl:2026-12-02:arsenal-fc~brentford-fc"
