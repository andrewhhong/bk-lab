"""EV rules (docs/status/2026-12-25-profitability-upgrades.md): EV bars by pick class, the dual de-vig gate, sweep
floors, the retired injury_latency picks and the post-injury-news guard, paused yes-only scorer props, the
Kalshi-exact pilot, and the paper_trades bookkeeping columns."""

import dataclasses
import datetime as dt

import duckdb
import pytest
from test_injury import NOW as INJURY_NOW
from test_injury import _prop, _team

from bk_lab import config, db, feed, odds
from bk_lab.backtest import replay
from bk_lab.config import KalshiPilot, Scan, Sweep
from bk_lab.fair import devig, engine
from bk_lab.ingest import nba_injuries as ni
from bk_lab.ingest.base import ET, PriceRow
from bk_lab.models import injury
from bk_lab.scan import bars, edges
from bk_lab.scan import boost as bst

BOOK = next(b for b, w in engine.BASE_WEIGHTS.items() if w == 0)  # the scanned retail book: never in its own fair
NOW = dt.datetime(2026, 12, 2, 23, 0, tzinfo=dt.UTC)  # 6 PM ET
START = NOW + dt.timedelta(hours=3)
KEY = "nba:2026-12-02:DEN~PHI"
M = dt.timedelta(minutes=1)
am = odds.american_to_decimal
MORNING = Sweep("morning", dt.time(5, 0), dt.time(16, 0), 0.0325)


def row(book, market, sel, dec=None, line=None, part=None, ts=None, key=KEY, league="nba", sport="basketball", **kw):
    return PriceRow(ts=ts or NOW - M, source=book, book=book, sport=sport, league=league, event_key=key,
                    source_event_id="1", start_time=START, home="PHI", away="DEN", market=market, period="game",
                    selection=sel, participant=part, line=line, price_decimal=dec,
                    price_kind="current" if book == BOOK else "live", **kw)


def pin(market, over_under=(-110, -110), line=None, part=None, sels=("over", "under"), **kw):
    """A two-sided Pinnacle market; -110/-110 is a 50% fair under every de-vig method."""
    return [row("pinnacle", market, s, am(a), line, part, **kw) for s, a in zip(sels, over_under, strict=True)]


def at_ev(p, ev):
    """The decimal price whose EV against fair probability `p` is `ev`."""
    return (1 + ev) / p


def scan(con, cfg=None, now=NOW):
    stats = {}
    flags, watch = edges.scan_tiers(con, cfg or config.Config(), now, stats=stats)
    return flags, watch, stats


def run(con, cfg=None, now=NOW, alert=False):
    """One scan, recorded the way `bk scan` records it."""
    cfg = cfg or config.Config()
    flags, watch, stats = scan(con, cfg, now)
    edges.record(con, flags, cfg, now, alert=alert)
    new = edges.record_pilot(con, stats["pilot"], cfg, now, alert=alert)
    edges.record_watch(con, watch)
    return flags, watch, stats, new


def trades(con, cols="strategy, hold_reason", where="TRUE"):
    return con.execute(f"SELECT {cols} FROM paper_trades WHERE {where} ORDER BY strategy, trade_id").fetchall()


def feed_cfg(**scan_kw):
    cfg = config.Config()
    cfg.feed.emit_tier = True
    for k, v in scan_kw.items():
        setattr(cfg.scan, k, v)
    return cfg


# ---------------------------------------------------------------- config

def test_defaults_are_the_documented_thresholds():
    sc = Scan()
    assert sc.min_edge == 0.02                      # core bar: near-even / favourite straights
    assert sc.prop_under_min_edge == 0.015          # sharp-fair prop Unders stay at 1.5%
    assert sc.prop_over_min_edge == 0.05 and sc.team_total_under_min_edge == 0.05
    assert sc.longshot_decimal == 2.20 and sc.longshot_min_edge == 0.0325 and sc.boost_min_edge == 0.0325
    assert sc.dual_devig is True
    assert sc.enable_injury_latency is False and sc.injury_news_guard_min == 40.0
    assert sc.enable_scorer_props is False and sc.scorer_markets == ("player_touchdowns", "player_goals")
    assert sc.edge_requires_sharp is False          # exchange-quality fairs can still be edges unless switched on
    assert sc.sweeps == ()  # no time-of-day floor in code: lab.toml sets it (the example config ships one)
    kp = KalshiPilot()
    assert kp.enabled is False and kp.tag == "kalshi_exact_100"
    assert (kp.min_edge, kp.max_decimal, kp.stake, kp.max_picks) == (0.0325, 2.20, 5.0, 100)
    assert kp.leagues == ("nba",) and kp.markets == ("spread", "total")


def test_example_config_carries_the_documented_thresholds():
    cfg = config.load(config.ROOT / "config" / "lab.example.toml")
    sc = cfg.scan
    assert (sc.min_edge, sc.prop_under_min_edge, sc.prop_over_min_edge, sc.team_total_under_min_edge) == (
        0.02, 0.015, 0.05, 0.05)
    assert (sc.longshot_decimal, sc.longshot_min_edge, sc.boost_min_edge, sc.max_decimal) == (2.20, 0.0325, 0.0325, 3.0)
    assert sc.dual_devig and not sc.enable_injury_latency and not sc.enable_scorer_props
    assert sc.injury_news_guard_min == 40.0 and sc.watch_min_edge == 0.01 and not sc.edge_requires_sharp
    assert sc.sweeps == (Sweep("morning", dt.time(5, 0), dt.time(16, 0), 0.0325),)
    assert cfg.kalshi_pilot == KalshiPilot() and cfg.kalshi_pilot.enabled is False   # the pilot ships switched off
    assert sc.target_books == ("retail",) and cfg.retail.book == "retail"


def test_every_threshold_is_configurable(tmp_path):
    p = tmp_path / "lab.toml"
    p.write_text("""
[scan]
min_edge = 0.03
prop_under_min_edge = 0.02
prop_over_min_edge = 0.06
team_total_under_min_edge = 0.07
longshot_decimal = 2.5
longshot_min_edge = 0.04
boost_min_edge = 0.05
dual_devig = false
edge_requires_sharp = true
enable_injury_latency = true
injury_news_guard_min = 25
enable_scorer_props = true
scorer_markets = ["player_goals"]
[scan.sweeps.morning]
start_et = "08:00"
end_et = "12:30"
min_edge = 0.04
[scan.sweeps.late]
start_et = "23:00"
end_et = "02:00"
min_edge = 0.05
[kalshi_pilot]
enabled = true
tag = "kalshi_exact_200"
min_edge = 0.04
max_decimal = 2.0
stake = 6
max_picks = 200
leagues = ["nba", "nhl"]
markets = ["total"]
""")
    cfg = config.load(p)
    sc = cfg.scan
    assert (sc.min_edge, sc.prop_under_min_edge, sc.prop_over_min_edge, sc.team_total_under_min_edge,
            sc.longshot_decimal, sc.longshot_min_edge, sc.boost_min_edge) == (0.03, 0.02, 0.06, 0.07, 2.5, 0.04, 0.05)
    assert not sc.dual_devig and sc.enable_injury_latency and sc.enable_scorer_props and sc.edge_requires_sharp
    assert sc.injury_news_guard_min == 25.0 and sc.scorer_markets == ("player_goals",)
    assert sc.sweeps == (Sweep("morning", dt.time(8, 0), dt.time(12, 30), 0.04),
                         Sweep("late", dt.time(23, 0), dt.time(2, 0), 0.05))
    assert cfg.kalshi_pilot == KalshiPilot(True, "kalshi_exact_200", 0.04, 2.0, 6.0, 200, ("nba", "nhl"), ("total",))


def test_a_scan_table_without_the_new_keys_keeps_the_defaults(tmp_path):
    p = tmp_path / "lab.toml"
    p.write_text("[scan]\nmin_edge = 0.025\n")
    cfg = config.load(p)
    assert dataclasses.replace(cfg.scan, min_edge=0.02) == Scan() and cfg.kalshi_pilot == KalshiPilot()


@pytest.mark.parametrize("body", ['start_et = "8am"\nend_et = "12:00"\nmin_edge = 0.03',
                                  'start_et = "08:00"\nmin_edge = 0.03',
                                  'start_et = "08:00"\nend_et = "12:00"\nmin_edge = "high"'])
def test_a_bad_sweep_table_is_a_config_error(tmp_path, body):
    p = tmp_path / "lab.toml"
    p.write_text(f"[scan.sweeps.morning]\n{body}\n")
    with pytest.raises(ValueError, match=r"scan\.sweeps\.morning"):
        config.load(p)


# ---------------------------------------------------------------- class bars

@pytest.mark.parametrize("market,sel,american,quality,bar,rule", [
    ("moneyline", "DEN", -150, "sharp", 0.02, "core"),            # favourite straight: the core bar
    ("spread", "DEN", -110, "sharp", 0.02, "core"),
    ("total", "over", 100, "sharp", 0.02, "core"),
    ("total", "under", -105, "sharp", 0.02, "core"),              # a game-total Under is not a team-total Under
    ("moneyline", "PHI", 120, "sharp", 0.02, "core"),             # +120 exactly is not a longshot
    ("moneyline", "PHI", 121, "sharp", 0.0325, "longshot"),       # above +120
    ("moneyline", "PHI", 200, "sharp", 0.0325, "longshot"),
    ("player_points", "under", -115, "sharp", 0.015, "prop_under"),   # sharp-fair prop Under keeps 1.5%
    ("player_points", "under", -115, "exchange", 0.02, "core"),   # the exception needs the sharp fair
    ("player_points", "under", -115, "model", 0.02, "core"),
    ("player_points", "under", 130, "sharp", 0.0325, "longshot"),  # a longshot prop Under is a longshot first
    ("player_points", "over", -115, "sharp", 0.05, "prop_over"),
    ("player_points", "over", 150, "sharp", 0.05, "prop_over"),   # prop Over + longshot: the higher bar
    ("player_goals", "over", 180, "sharp", 0.05, "prop_over"),
    ("team_total", "under", -110, "sharp", 0.05, "team_total_under"),
    ("team_total", "under", 140, "sharp", 0.05, "team_total_under"),
    ("team_total", "over", -110, "sharp", 0.02, "core"),          # team-total Overs stay on the core bar
])
def test_class_bar(market, sel, american, quality, bar, rule):
    assert bars.class_bar(Scan(), market, sel, am(american), quality) == bars.Bar(bar, rule)


def test_class_bars_follow_config():
    sc = Scan(min_edge=0.03, prop_under_min_edge=0.01, prop_over_min_edge=0.08, team_total_under_min_edge=0.06,
              longshot_decimal=2.0, longshot_min_edge=0.045)
    assert bars.class_bar(sc, "moneyline", "DEN", 1.8, "sharp") == bars.Bar(0.03, "core")
    assert bars.class_bar(sc, "moneyline", "DEN", 2.05, "sharp") == bars.Bar(0.045, "longshot")
    assert bars.class_bar(sc, "player_assists", "under", 1.8, "sharp") == bars.Bar(0.01, "prop_under")
    assert bars.class_bar(sc, "player_assists", "over", 1.8, "sharp") == bars.Bar(0.08, "prop_over")
    assert bars.class_bar(sc, "team_total", "under", 1.8, "sharp") == bars.Bar(0.06, "team_total_under")
    # a stricter class never LOWERS the bar: longshot 2% under a 3% core stays 3%
    assert bars.class_bar(dataclasses.replace(sc, longshot_min_edge=0.02), "moneyline", "DEN", 2.5, "sharp") == \
        bars.Bar(0.03, "core")


# ---------------------------------------------------------------- de-vig EVs and the dual gate

def test_shin_is_additive_on_two_way_markets():
    for prices in ([1.91, 1.91], [1.5, 2.7], [1.2, 4.8], [1.05, 11.0]):
        assert devig.shin(prices) == pytest.approx(devig.additive(prices), abs=1e-9)


def test_two_way_evs_match_each_devig_method():
    fav, dog = am(-250), am(205)
    evs = bars.two_way_evs(fav, dog, 1.44)
    assert set(evs) == set(bars.DEVIG_METHODS) == {"multiplicative", "power", "shin"}
    for m in bars.DEVIG_METHODS:
        assert evs[m] == pytest.approx(odds.ev(devig.devig([fav, dog], m)[0], 1.44))
    # power moves more of the margin onto the longshot: multiplicative is the low EV on a favourite, power on a dog
    assert evs["multiplicative"] < evs["power"]
    dog_evs = bars.two_way_evs(dog, fav, 3.2)
    assert dog_evs["power"] < dog_evs["multiplicative"]
    assert bars.gate_ev(evs["power"], evs) == evs["multiplicative"]
    assert bars.gate_ev(dog_evs["multiplicative"], dog_evs) == dog_evs["power"]


@pytest.mark.parametrize("side,other", [(None, 1.9), (1.9, None), (1.0, 1.9), (1.9, float("inf"))])
def test_two_way_evs_without_a_complete_market_are_none(side, other):
    assert bars.two_way_evs(side, other, 2.0) == {"multiplicative": None, "power": None, "shin": None}


def test_gate_ev_is_the_lowest_available_ev():
    evs = {"multiplicative": 0.018, "power": 0.031, "shin": 0.001}
    assert bars.gate_ev(0.031, evs) == 0.018                  # min(EV_power, EV_mult); Shin is logged, not gating
    assert bars.gate_ev(0.012, evs) == 0.012                  # never above the consensus EV shown for the pick
    assert bars.gate_ev(0.031, evs, dual=False) == 0.031      # the rule can be switched off
    assert bars.gate_ev(0.031, {"multiplicative": None, "power": 0.025, "shin": None}) == 0.025  # one method only
    assert bars.gate_ev(0.031, dict.fromkeys(bars.DEVIG_METHODS)) == 0.031  # neither (model fair): consensus EV
    assert bars.gate_ev(0.031, {}) == 0.031


def test_devig_evs_from_fair_lines_per_method(con):
    db.insert_prices(con, pin("moneyline", (-250, 205), sels=("DEN", "PHI")))
    rows = engine.event_rows(con, KEY, NOW)
    by = {m: engine.build_fair_lines(rows, KEY, method=m, method_3way=m) for m in bars.DEVIG_METHODS}
    evs = bars.devig_evs(by, "moneyline", "game", "DEN", None, None, 1.44)
    assert evs == pytest.approx(bars.two_way_evs(am(-250), am(205), 1.44))
    # one fetch serves every method, and the default build is unchanged (power on a two-way market)
    assert engine.build_fair_lines(rows, KEY)[0].probs == engine.fair_lines(con, KEY, NOW)[0].probs == by["power"][0].probs
    # no fair for the pick under a method -> None, never a guess
    assert bars.devig_evs(by, "total", "game", "over", 228.5, None, 1.9) == dict.fromkeys(bars.DEVIG_METHODS)
    assert bars.devig_evs({}, "moneyline", "game", "DEN", None, None, 1.44) == dict.fromkeys(bars.DEVIG_METHODS)


# ---------------------------------------------------------------- judge: tier + hold reason

EVS = {"multiplicative": 0.06, "power": 0.06, "shin": 0.06}
SHARP_ONLY = Scan(edge_requires_sharp=True)


def judge(sc=None, market="total", selection="over", decimal=1.95, quality="sharp", edge=0.06, evs=None, **kw):
    return bars.judge(sc or Scan(), market=market, selection=selection, decimal=decimal, quality=quality, edge=edge,
                      evs=EVS if evs is None else evs, **kw)


def test_judge_edge_at_the_bar_and_watch_just_under_it():
    v = judge(edge=0.02, evs=dict.fromkeys(bars.DEVIG_METHODS, 0.02))
    assert (v.tier, v.hold, v.bar, v.rule, v.gate_ev) == ("edge", None, 0.02, "core", 0.02)  # >= bar is an edge
    v = judge(edge=0.0199, evs=dict.fromkeys(bars.DEVIG_METHODS, 0.0199))
    assert (v.tier, v.hold) == ("watch", "below_bar")
    assert judge(market="player_points", edge=0.049).hold == "below_bar"            # prop Over needs 5%
    assert judge(market="player_points", edge=0.05, evs=dict.fromkeys(EVS, 0.05)).tier == "edge"
    assert judge(market="team_total", selection="under", edge=0.049).hold == "below_bar"
    assert judge(market="team_total", selection="under", edge=0.05, evs=dict.fromkeys(EVS, 0.05)).tier == "edge"
    assert judge(market="player_points", selection="under", edge=0.015, evs=dict.fromkeys(EVS, 0.015)).tier == "edge"
    assert judge(decimal=2.21, edge=0.03, evs=dict.fromkeys(EVS, 0.03)).hold == "below_bar"   # longshot needs 3.25%
    assert judge(decimal=2.21, edge=0.0325, evs=dict.fromkeys(EVS, 0.0325)).tier == "edge"


def test_judge_needs_both_devig_methods_to_clear_the_bar():
    split = {"multiplicative": 0.012, "power": 0.026, "shin": 0.019}
    v = judge(edge=0.026, evs=split)
    assert (v.tier, v.hold, v.gate_ev) == ("watch", "devig_disagree", 0.012)
    assert judge(edge=0.026, evs={**split, "multiplicative": 0.02}).tier == "edge"
    assert judge(Scan(dual_devig=False), edge=0.026, evs=split).tier == "edge"      # configurable
    # applies to every class bar, not only the core one
    assert judge(market="player_points", edge=0.055, evs={**EVS, "power": 0.048}).hold == "devig_disagree"
    assert judge(market="player_points", selection="under", edge=0.02, evs={**EVS, "multiplicative": 0.014}).hold == \
        "devig_disagree"


def test_judge_policy_holds_and_their_order():
    assert judge(quality="exchange").tier == "edge"                                 # default: exchange fairs allowed
    assert judge(SHARP_ONLY, quality="exchange").hold == "exchange_only"
    assert judge(SHARP_ONLY).tier == "edge"                                         # a sharp fair is never held for it
    assert judge(market="player_goals", edge=0.08, evs=dict.fromkeys(EVS, 0.08)).hold == "scorer_paused"
    assert judge(market="player_points", selection="under", injury_news=True).hold == "injury_news"
    assert judge(injury_news=True).tier == "edge"                                   # the guard is for props only
    assert judge(sweep=MORNING, edge=0.03, evs=dict.fromkeys(EVS, 0.03)).hold == "sweep_deferred"
    # an EV reason outranks every policy hold: a held row is always an edge that policy held back
    assert judge(market="player_goals", edge=0.03, injury_news=True, sweep=MORNING).hold == "below_bar"
    both = dict(market="player_goals", edge=0.08, evs=dict.fromkeys(EVS, 0.08), injury_news=True, sweep=MORNING)
    assert judge(SHARP_ONLY, quality="exchange", **both).hold == "exchange_only"
    assert judge(**both).hold == "scorer_paused"
    assert judge(Scan(enable_scorer_props=True), **both).hold == "injury_news"
    assert bars.HOLDS == ("below_bar", "devig_disagree", "exchange_only", "scorer_paused", "injury_news",
                          "sweep_deferred")
    # exchange_ok (the pilot's question) lifts the exchange-only hold and no other
    assert judge(SHARP_ONLY, quality="exchange", exchange_ok=True).tier == "edge"
    assert judge(SHARP_ONLY, quality="exchange", exchange_ok=True, **both).hold == "scorer_paused"
    assert judge(Scan(edge_requires_sharp=True, enable_scorer_props=True), quality="exchange", exchange_ok=True,
                 **both).hold == "injury_news"
    assert judge(SHARP_ONLY, quality="exchange", exchange_ok=True, sweep=MORNING, edge=0.03,
                 evs=dict.fromkeys(EVS, 0.03)).hold == "sweep_deferred"
    assert judge(SHARP_ONLY, quality="exchange", exchange_ok=True, edge=0.019).hold == "below_bar"


def test_judge_sweep_raises_the_bar_never_lowers_it():
    def ev(x):
        return dict.fromkeys(EVS, x)

    v = judge(sweep=MORNING, edge=0.0325, evs=ev(0.0325))
    assert (v.tier, v.bar, v.rule) == ("edge", 0.0325, "core")
    v = judge(sweep=MORNING, edge=0.0324, evs=ev(0.0324))
    assert (v.tier, v.hold, v.bar) == ("watch", "sweep_deferred", 0.0325)           # 2.0-3.25%: deferred
    assert judge(sweep=MORNING, edge=0.019, evs=ev(0.019)).hold == "below_bar"      # under its class bar anyway
    # prop Unders: 1.5% class bar, still 3.25% while the morning sweep is open
    assert judge(market="player_points", selection="under", sweep=MORNING, edge=0.02, evs=ev(0.02)).hold == \
        "sweep_deferred"
    # a 5% class stays at 5% in the morning: the sweep floor is lower
    v = judge(market="player_points", sweep=MORNING, edge=0.04, evs=ev(0.04))
    assert (v.hold, v.bar) == ("below_bar", 0.05)
    assert judge(market="player_points", sweep=MORNING, edge=0.05, evs=ev(0.05)).tier == "edge"


# ---------------------------------------------------------------- sweeps

def et(h, m=0, day=2, month=12):
    return dt.datetime(2026, month, day, h, m, tzinfo=ET)


def test_active_sweep_windows_in_eastern_time():
    sc = Scan(sweeps=(MORNING,))
    assert bars.active_sweep(sc, et(8, 30)) == MORNING
    assert bars.active_sweep(sc, et(5, 0)) == MORNING           # start inclusive
    assert bars.active_sweep(sc, et(15, 59)) == MORNING
    assert bars.active_sweep(sc, et(16, 0)) is None             # end exclusive: the evening window
    assert bars.active_sweep(sc, et(17, 0)) is None and bars.active_sweep(sc, et(4, 59)) is None
    assert bars.active_sweep(sc, dt.datetime(2026, 12, 2, 13, 30, tzinfo=dt.UTC)) == MORNING   # 8:30 AM EST
    assert bars.active_sweep(sc, dt.datetime(2026, 12, 2, 22, 0, tzinfo=dt.UTC)) is None       # 5 PM EST
    assert bars.active_sweep(Scan(), et(8, 30)) is None         # no sweeps configured


def test_active_sweep_follows_daylight_saving():
    """The window is America/New_York wall-clock time: the same UTC instant falls on either side of the 16:00 close
    depending on whether ET is on standard (UTC-5) or daylight (UTC-4) time."""
    sc = Scan(sweeps=(MORNING,))

    def utc(month, day, h, m=0):
        return dt.datetime(2026, month, day, h, m, tzinfo=dt.UTC)

    assert bars.active_sweep(sc, utc(7, 2, 19, 30)) == MORNING     # 3:30 PM EDT: still open
    assert bars.active_sweep(sc, utc(7, 2, 20, 30)) is None        # 4:30 PM EDT: closed
    assert bars.active_sweep(sc, utc(12, 2, 20, 30)) == MORNING    # 3:30 PM EST: the same UTC time is open in winter
    assert bars.active_sweep(sc, utc(12, 2, 21, 0)) is None        # 4:00 PM EST
    assert bars.active_sweep(sc, utc(7, 2, 9, 0)) == MORNING       # 5:00 AM EDT: opens an hour earlier in UTC
    assert bars.active_sweep(sc, utc(12, 2, 9, 0)) is None         # 4:00 AM EST
    # across both 2026 changeovers (Mar 8 spring forward, Nov 1 fall back) the ET wall clock decides
    for month, day in ((3, 7), (3, 8), (3, 9), (10, 31), (11, 1), (11, 2)):
        assert bars.active_sweep(sc, et(15, 59, day, month)) == MORNING
        assert bars.active_sweep(sc, et(16, 0, day, month)) is None
        assert bars.active_sweep(sc, et(5, 0, day, month)) == MORNING
        assert bars.active_sweep(sc, et(4, 59, day, month)) is None


def test_active_sweep_wraps_midnight_and_takes_the_strictest_overlap():
    late = Sweep("late", dt.time(23, 0), dt.time(2, 0), 0.05)
    early = Sweep("early", dt.time(5, 0), dt.time(9, 0), 0.06)
    sc = Scan(sweeps=(MORNING, late, early))
    assert bars.active_sweep(sc, et(23, 30)) == late and bars.active_sweep(sc, et(1, 59)) == late
    assert bars.active_sweep(sc, et(2, 0)) is None
    assert bars.active_sweep(sc, et(8, 0)) == early and bars.active_sweep(sc, et(10, 0)) == MORNING


# ---------------------------------------------------------------- scanner: class bars end to end

def test_core_bar_is_two_percent(con):
    db.insert_prices(con, pin("total", line=228.5) + pin("spread", line=-3.5, sels=("DEN", "PHI"))[:1]
                     + [row("pinnacle", "spread", "PHI", am(-110), 3.5),
                        row(BOOK, "total", "over", at_ev(0.5, 0.025), 228.5),    # +2.5% -> edge
                        row(BOOK, "spread", "DEN", at_ev(0.5, 0.017), -3.5)])    # +1.7% -> watch
    flags, watch, stats = scan(con)
    assert [(f.market, f.tier, f.bar, f.bar_rule, f.hold) for f in flags] == [("total", "edge", 0.02, "core", None)]
    assert [(f.market, f.tier, f.bar, f.hold) for f in watch] == [("spread", "watch", 0.02, "below_bar")]
    assert stats["holds"] == {"below_bar": 1}
    assert all(f.book == BOOK == "retail" for f in flags + watch)


def test_prop_unders_keep_the_lower_bar_and_overs_need_five_percent(con):
    props = []
    for who, sel, ev in (("Jamal Murray", "under", 0.017), ("Nikola Jokic", "over", 0.045),
                         ("Aaron Gordon", "over", 0.055)):
        props += [*pin("player_points", line=20.5, part=who), row(BOOK, "player_points", sel, at_ev(0.5, ev), 20.5, who)]
    db.insert_prices(con, props)
    flags, watch, _ = scan(con)
    got = {f.participant: (f.selection, f.tier, f.bar, f.bar_rule, f.hold) for f in flags + watch}
    assert got == {"jamal murray": ("under", "edge", 0.015, "prop_under", None),      # 1.7% Under: an edge
                   "nikola jokic": ("over", "watch", 0.05, "prop_over", "below_bar"),  # 4.5% Over: watch
                   "aaron gordon": ("over", "edge", 0.05, "prop_over", None)}
    cfg = config.Config()
    cfg.scan.prop_over_min_edge, cfg.scan.prop_under_min_edge = 0.04, 0.02
    flags, watch, _ = scan(con, cfg)
    assert {f.participant for f in flags} == {"nikola jokic", "aaron gordon"}
    assert [(f.participant, f.hold) for f in watch] == [("jamal murray", "below_bar")]


def test_team_total_unders_need_five_percent(con):
    db.insert_prices(con, pin("team_total", line=114.5, part="DEN") + pin("team_total", line=110.5, part="PHI") + [
        row(BOOK, "team_total", "under", at_ev(0.5, 0.045), 114.5, "DEN"),   # 4.5% Under -> watch
        row(BOOK, "team_total", "over", at_ev(0.5, 0.025), 110.5, "PHI")])   # 2.5% Over -> edge (core bar)
    flags, watch, _ = scan(con)
    assert [(f.participant, f.selection, f.bar_rule) for f in flags] == [("PHI", "over", "core")]
    assert [(f.participant, f.selection, f.bar, f.hold) for f in watch] == [("DEN", "under", 0.05, "below_bar")]
    db.insert_prices(con, [row(BOOK, "team_total", "under", at_ev(0.5, 0.055), 114.5, "DEN", ts=NOW)])
    flags, _, _ = scan(con)
    assert {(f.participant, f.selection, f.bar_rule) for f in flags} == {("PHI", "over", "core"),
                                                                         ("DEN", "under", "team_total_under")}
    cfg = config.Config()
    cfg.scan.team_total_under_min_edge = 0.06
    assert [f.participant for f in scan(con, cfg)[0]] == ["PHI"]


def test_longshots_need_three_and_a_quarter_percent(con):
    prices = [am(-160), am(140)]
    p_dog = min(devig.power(prices)[1], devig.multiplicative(prices)[1])  # the gate's (lower) fair
    db.insert_prices(con, pin("moneyline", (-160, 140), sels=("DEN", "PHI")))

    def dog_at(ev, ts):
        db.insert_prices(con, [row(BOOK, "moneyline", "PHI", at_ev(p_dog, ev), ts=ts)])
        flags, watch, _ = scan(con)
        return flags, watch

    flags, watch = dog_at(0.028, NOW - M)                      # +2.8% at about +155: watch
    assert flags == [] and [(f.bar, f.bar_rule, f.hold) for f in watch] == [(0.0325, "longshot", "below_bar")]
    assert watch[0].book_decimal > 2.20
    flags, watch = dog_at(0.036, NOW)                          # +3.6%: edge
    assert watch == [] and [(f.bar, f.bar_rule) for f in flags] == [(0.0325, "longshot")]
    # the longshot cap (+200) still applies above the bar
    db.insert_prices(con, [*pin("total", (-400, 320), line=228.5), row(BOOK, "total", "under", am(400), 228.5)])
    assert all(f.market != "total" for f in scan(con)[0])


def test_edge_needs_both_power_and_multiplicative_ev(con):
    pinn = [am(-400), am(310)]
    p_pow, p_mult = devig.power(pinn)[0], devig.multiplicative(pinn)[0]
    assert p_mult < p_pow                                     # favourite: multiplicative is the stricter method
    price = at_ev(p_pow, 0.026)                               # +2.6% by power (the consensus method) ...
    assert odds.ev(p_mult, price) < 0.02                      # ... under the bar by multiplicative
    db.insert_prices(con, [*pin("moneyline", (-400, 310), sels=("DEN", "PHI")), row(BOOK, "moneyline", "DEN", price)])
    flags, watch, stats = scan(con)
    assert flags == [] and len(watch) == 1 and stats["holds"] == {"devig_disagree": 1}
    w = watch[0]
    assert w.hold == "devig_disagree" and w.edge == pytest.approx(0.026)
    assert w.ev_power == pytest.approx(0.026) and w.ev_mult == pytest.approx(odds.ev(p_mult, price))
    assert w.ev_shin == pytest.approx(odds.ev(devig.shin(pinn)[0], price))
    cfg = config.Config()
    cfg.scan.dual_devig = False                               # same data without the rule: an edge on power alone
    flags, watch, _ = scan(con, cfg)
    assert watch == [] and [f.tier for f in flags] == ["edge"]
    # a price that clears the bar under both methods is an edge with the rule on
    db.insert_prices(con, [row(BOOK, "moneyline", "DEN", at_ev(p_mult, 0.021), ts=NOW)])
    flags, _, _ = scan(con)
    assert len(flags) == 1 and min(flags[0].ev_mult, flags[0].ev_power) >= 0.02


def test_three_way_market_logs_all_three_evs_and_gates_on_the_lowest(con):
    key = "epl:2026-12-02:ARS~CHE"
    three = {"ARS": 2.10, "draw": 3.50, "CHE": 3.60}
    db.insert_prices(con, [row("pinnacle", "moneyline", s, d, key=key, league="epl", sport="soccer")
                           for s, d in three.items()]
                     + [row(BOOK, "moneyline", "ARS", 2.26, key=key, league="epl", sport="soccer")])
    flags, watch, _ = scan(con)
    f = (flags + watch)[0]
    # the engine de-vigs the selections in sorted order
    sels = sorted(three)
    probs = {m: devig.devig([three[s] for s in sels], m)[sels.index("ARS")] for m in bars.DEVIG_METHODS}
    assert f.ev_mult == pytest.approx(odds.ev(probs["multiplicative"], 2.26))
    assert f.ev_power == pytest.approx(odds.ev(probs["power"], 2.26))
    assert f.ev_shin == pytest.approx(odds.ev(probs["shin"], 2.26)) == pytest.approx(f.edge)  # Shin: the 3-way default
    gate = min(f.edge, f.ev_mult, f.ev_power)
    assert f.bar_rule == "longshot" and f.tier == ("edge" if gate >= 0.0325 else "watch")


# ---------------------------------------------------------------- exchange-only fairs

def exch(book, market, sel, mid, line, vol=5000.0, ts=None, key=KEY, league="nba"):
    return row(book, market, sel, 1 / (mid + 0.01), line, ts=ts, key=key, league=league, prob_bid=mid - 0.01,
               prob_ask=mid + 0.01, prob_mid=mid, volume=vol)


def kalshi_total(p_over, line=228.5, book="kalshi", **kw):
    return [exch(book, "total", "over", p_over, line, **kw), exch(book, "total", "under", 1 - p_over, line, **kw)]


def kalshi_spread(p_fav, line=3.5, **kw):
    return [exch("kalshi", "spread", "DEN", p_fav, -line, **kw), exch("kalshi", "spread", "PHI", 1 - p_fav, line, **kw)]


def test_exchange_only_fair_has_one_ev_under_every_method(con):
    """Exchange mids are not de-vigged: the three EVs equal the consensus EV, so the gate changes nothing there.
    Whether such a pick may be an edge is scan.edge_requires_sharp (off by default)."""
    db.insert_prices(con, pin("moneyline", (-150, 130), sels=("DEN", "PHI")) + kalshi_total(0.50)
                     + [row(BOOK, "total", "over", at_ev(0.5, 0.04), 228.5)])
    flags, watch, _ = scan(con)
    assert watch == [] and [(f.fair_quality, f.tier, f.hold) for f in flags] == [("exchange", "edge", None)]
    f = flags[0]
    assert f.ev_mult == f.ev_power == f.ev_shin == pytest.approx(f.edge) == pytest.approx(0.04)
    cfg = config.Config()
    cfg.scan.edge_requires_sharp = True
    flags, watch, stats = scan(con, cfg)
    assert flags == [] and [(w.fair_quality, w.tier, w.hold) for w in watch] == [("exchange", "watch", "exchange_only")]
    assert stats["holds"] == {"exchange_only": 1}


# ---------------------------------------------------------------- sweeps end to end

def sweep_cfg():
    cfg = feed_cfg()
    cfg.scan.sweeps = (MORNING,)
    return cfg


def test_morning_sweep_defers_the_marginal_band_to_the_evening(con):
    morning = dt.datetime(2026, 12, 2, 13, 30, tzinfo=dt.UTC)   # 8:30 AM ET
    evening = dt.datetime(2026, 12, 2, 22, 0, tzinfo=dt.UTC)    # 5 PM ET

    def seed(ts):
        db.insert_prices(con, pin("total", line=228.5, ts=ts) + pin("spread", line=-3.5, sels=("DEN", "PHI"), ts=ts)[:1]
                         + [row("pinnacle", "spread", "PHI", am(-110), 3.5, ts=ts),
                            row(BOOK, "total", "over", at_ev(0.5, 0.027), 228.5, ts=ts),   # 2.7%: the marginal band
                            row(BOOK, "spread", "DEN", at_ev(0.5, 0.04), -3.5, ts=ts)])    # 4.0%: strong enough

    cfg = sweep_cfg()
    seed(morning - M)
    flags, watch, stats, _ = run(con, cfg, morning)
    assert [(f.market, f.bar) for f in flags] == [("spread", 0.0325)]
    assert [(f.market, f.hold, f.bar, f.bar_rule) for f in watch] == [("total", "sweep_deferred", 0.0325, "core")]
    assert stats["holds"] == {"sweep_deferred": 1}
    assert trades(con) == [("edge_scan", None), ("edge_watch", "sweep_deferred")]
    tiers = {s["market"]: s["tier"] for s in feed.suggestions(con, cfg, morning + M)}
    assert tiers == {"spread": "edge", "total": "watch"}        # deferred: on the watchlist, not an edge
    # the evening window: the same 2.7% clears its class bar and becomes an edge, graded from the evening flag
    seed(evening - M)
    flags, watch, _, _ = run(con, cfg, evening)
    assert {f.market for f in flags} == {"spread", "total"} and watch == []
    assert {f.market: f.bar for f in flags} == {"spread": 0.02, "total": 0.02}
    rows = trades(con, "strategy, market, flagged_at, hold_reason", "market = 'total'")
    assert rows == [("edge_scan", "total", evening, None), ("edge_watch", "total", morning, "sweep_deferred")]
    published = {(s["market"], s["tier"], s["strategy"]) for s in feed.suggestions(con, cfg, evening + M)}
    assert {("spread", "edge", "edge_scan"), ("total", "edge", "edge_scan")} <= published
    # without a configured sweep the morning scan judges on the class bar alone
    assert {f.market for f in scan(con, feed_cfg(), morning)[0]} == {"spread", "total"}


# ---------------------------------------------------------------- paused yes-only scorer props

@pytest.mark.parametrize("league,sport,market", [("nfl", "football", "player_touchdowns"),
                                                 ("nhl", "hockey", "player_goals")])
def test_yes_only_scorer_props_are_paper_only_by_default(con, league, sport, market):
    key = f"{league}:2026-12-02:DEN~PHI"
    kw = dict(key=key, league=league, sport=sport)
    who = "Courtland Sutton"
    db.insert_prices(con, pin(market, (-110, -110), 0.5, who, **kw) + pin("player_shots", (-110, -110), 2.5, who, **kw) + [
        row(BOOK, market, "over", at_ev(0.5, 0.08), 0.5, who, **kw),             # anytime scorer "yes" at +8%
        row(BOOK, market, "under", at_ev(0.5, 0.03), 0.5, who, ts=NOW - 2 * M, **kw),   # the "no" side
        row(BOOK, "player_shots", "over", at_ev(0.5, 0.08), 2.5, who, **kw)])    # another prop Over
    flags, watch, stats, _new = run(con, alert=True)
    assert {(f.market, f.selection) for f in flags} == {(market, "under"), ("player_shots", "over")}
    assert [(f.market, f.selection, f.hold, f.tier) for f in watch] == [(market, "over", "scorer_paused", "watch")]
    assert stats["holds"] == {"scorer_paused": 1}
    assert trades(con, "strategy, hold_reason", f"market = '{market}' AND selection_code = 'over'") == [
        ("edge_watch", "scorer_paused")]                                         # paper-logged, CLV still tracked
    assert con.execute("SELECT count(*) FROM alerts a JOIN paper_trades t ON t.trade_id = a.alert_id "
                       "WHERE t.selection_code = 'over' AND t.market = ?", [market]).fetchone()[0] == 0  # never alerted
    cfg = config.Config()
    cfg.scan.enable_scorer_props = True                                          # the explicit opt-in
    flags, watch, _ = scan(con, cfg)
    assert (market, "over") in {(f.market, f.selection) for f in flags} and watch == []


def test_scorer_markets_are_configurable():
    sc = Scan(scorer_markets=("player_anytime_td",))
    assert bars.is_scorer_yes(sc, "player_anytime_td", "over") and not bars.is_scorer_yes(sc, "player_goals", "over")
    assert bars.is_scorer_yes(Scan(), "player_goals", "over") and bars.is_scorer_yes(Scan(), "player_touchdowns", "over")
    assert not bars.is_scorer_yes(Scan(), "player_goals", "under")               # "no" side: not a yes-only prop
    assert not bars.is_scorer_yes(Scan(), "player_touchdown_passes", "over")     # a passing prop, not a scorer prop
    assert not bars.is_scorer_yes(Scan(), "player_points", "over")


# ---------------------------------------------------------------- post-injury-news staleness guard

def news(con, minutes_ago, team="DEN", old="Questionable", new="Out", source="nba_report", day=dt.date(2026, 12, 2),
         now=NOW):
    con.execute(ni.DDL)
    return ni._change(con, now - minutes_ago * M, source, day, "DEN@PHI", team, "Nikola Jokic", old, new, "Injury", "")


def seed_prop_edge(con, ts=None):
    db.insert_prices(con, pin("player_points", line=20.5, part="Jamal Murray", ts=ts) + pin("total", line=228.5, ts=ts) + [
        row(BOOK, "player_points", "under", at_ev(0.5, 0.04), 20.5, "Jamal Murray", ts=ts),
        row(BOOK, "total", "over", at_ev(0.5, 0.04), 228.5, ts=ts)])


def held(con, cfg=None, now=NOW):
    flags, watch, stats = scan(con, cfg, now)
    return ({f.market for f in flags}, [(f.market, f.hold) for f in watch], stats["holds"])


def test_props_are_held_for_forty_minutes_after_injury_news(con):
    seed_prop_edge(con)
    assert held(con) == ({"player_points", "total"}, [], {})                    # no injury table yet: no guard
    news(con, 10)
    assert held(con) == ({"total"}, [("player_points", "injury_news")], {"injury_news": 1})   # game lines unaffected
    assert ni.recent_news(con, NOW, 40) == [("DEN", dt.date(2026, 12, 2), NOW - 10 * M)]


@pytest.mark.parametrize("minutes_ago,guarded", [(0, True), (39, True), (40, False), (41, False), (120, False)])
def test_injury_guard_window_boundaries(con, minutes_ago, guarded):
    seed_prop_edge(con)
    news(con, minutes_ago)
    assert ("player_points" not in held(con)[0]) is guarded


def test_injury_guard_is_configurable_and_can_be_switched_off(con):
    seed_prop_edge(con)
    news(con, 30)
    cfg = config.Config()
    cfg.scan.injury_news_guard_min = 20
    assert "player_points" in held(con, cfg)[0]
    cfg.scan.injury_news_guard_min = 60
    assert held(con, cfg)[1] == [("player_points", "injury_news")]
    news(con, 55, team="PHI")                                                    # either team's news counts
    assert len(ni.recent_news(con, NOW, 60)) == 2
    cfg.scan.injury_news_guard_min = 0
    assert "player_points" in held(con, cfg)[0] and ni.recent_news(con, NOW, 0) == []


@pytest.mark.parametrize("kw", [
    dict(team="BOS"),                                    # a team that is not in this game
    dict(day=dt.date(2026, 12, 3)),                      # the same team's next game
    dict(old="Probable", new="Available"),               # not material
    dict(old=None, new="Probable"),
    dict(old="Out", new="Out"),
])
def test_injury_guard_ignores_news_that_is_not_about_this_game(con, kw):
    seed_prop_edge(con)
    news(con, 10, **kw)
    assert "player_points" in held(con)[0]


@pytest.mark.parametrize("kw", [
    dict(old="Questionable", new="Out"), dict(old="Out", new="Available"), dict(old="Out", new="Removed"),
    dict(old=None, new="Doubtful"), dict(old="Available", new="Questionable"), dict(old="Questionable", new="Probable"),
    dict(team="PHI"),
    dict(old=None, new="Available", source="note:beat", day=None),  # a beat-writer note is always news
])
def test_injury_guard_holds_on_material_news_for_either_team(con, kw):
    seed_prop_edge(con)
    news(con, 10, **kw)
    assert held(con)[1] == [("player_points", "injury_news")]


def test_a_note_written_the_night_before_guards_the_next_days_game(con):
    """import_notes stores the ET day the note was written as game_date. A late-evening note about tomorrow's game
    must still hold that game's props: a note is matched on its team, not on that date."""
    now = dt.datetime(2026, 12, 2, 4, 30, tzinfo=dt.UTC)                        # 11:30 PM ET on Dec 1; KEY is Dec 2
    seed_prop_edge(con, ts=now - M)
    assert "player_points" in held(con, now=now)[0]
    written = now - 10 * M
    news(con, 10, old=None, new="Out", source="note:beat", day=written.astimezone(ET).date(), now=now)
    assert written.astimezone(ET).date() == dt.date(2026, 12, 1)                # not the game's date
    assert held(con, now=now)[1] == [("player_points", "injury_news")]
    assert ni.recent_news(con, now, 40) == [("DEN", None, written)]
    # an official report change for another game date of the same team still does not count
    con.execute("DELETE FROM injury_changes")
    news(con, 10, day=dt.date(2026, 12, 1), now=now)
    assert "player_points" in held(con, now=now)[0]


def test_injury_guard_is_point_in_time_and_nba_only(con):
    seed_prop_edge(con)
    news(con, -5)                                                               # detected 5 min AFTER this scan
    assert "player_points" in held(con)[0]
    later = NOW + 20 * M
    seed_prop_edge(con, ts=later - M)
    assert held(con, now=later)[1] == [("player_points", "injury_news")]        # 15 min after the news
    # another league's game between teams with the same codes is not this news
    key = "nhl:2026-12-02:DEN~PHI"
    kw = dict(key=key, league="nhl", sport="hockey", ts=later - M)
    db.insert_prices(con, [*pin("player_shots", line=2.5, part="Some Skater", **kw),
                           row(BOOK, "player_shots", "under", at_ev(0.5, 0.04), 2.5, "Some Skater", **kw)])
    flags, _, _ = scan(con, now=later)
    assert [f.league for f in flags if f.market == "player_shots"] == ["nhl"]


def test_a_prop_flagged_after_injury_news_is_logged_as_a_held_watch_pick(con):
    """The guard holds what a scan flags inside the window: the pick is paper-logged with its reason and is an edge
    again once the window has passed."""
    cfg = feed_cfg()
    news(con, 2)
    seed_prop_edge(con)
    flags, _watch, _, new = run(con, cfg, alert=True)
    assert "player_points" not in {f.market for f in flags} and "player_points" not in {f.market for f in new}
    assert trades(con, "strategy, hold_reason", "market = 'player_points'") == [("edge_watch", "injury_news")]
    def prop(t):
        return [(s["tier"], s["strategy"]) for s in feed.suggestions(con, cfg, t) if s["market"] == "player_points"]

    assert prop(NOW + M) == [("watch", "edge_watch")]
    # a consumer without tiers reads every row as an edge: the held pick is left out entirely
    assert [s for s in feed.suggestions(con, config.Config(), NOW + M) if s["market"] == "player_points"] == []
    # 45 minutes after the news the guard has lifted and the pick is flagged as an edge
    after = NOW + 43 * M
    seed_prop_edge(con, ts=after - M)
    flags, _, _, _ = run(con, cfg, after)
    assert "player_points" in {f.market for f in flags}
    assert ("edge", "edge_scan") in prop(after + M)


# ---------------------------------------------------------------- injury_latency retired

def injury_change(con):
    _team(con)
    before = NOW - 20 * M
    db.insert_prices(con, [_prop(BOOK, "over", am(-110), 19.5, before), _prop(BOOK, "under", am(-110), 19.5, before),
                           _prop("pinnacle", "over", am(-110), 19.5, before),
                           _prop("pinnacle", "under", am(-110), 19.5, before)])
    con.execute(ni.DDL)
    return ni._change(con, NOW, "nba_report", dt.date(2026, 12, 2), "BBB@AAA", "AAA", "Xavier Star", "Questionable",
                      "Out", "Injury", "")


def test_injury_latency_emits_no_picks_by_default(con):
    ch = injury_change(con)
    alerts = injury.process_changes(con, [ch], config.Config())
    assert len(alerts) == 1 and alerts[0]["actionable"] is False
    assert con.execute("SELECT count(*) FROM paper_trades").fetchone()[0] == 0   # no injury_latency flags logged
    md = injury.to_markdown(alerts)
    assert "context only, injury_latency picks are retired" in md and "model edge" not in md
    assert "Yan Wing" in md and "model P(over)" in md                            # the projections stay as context
    # the latency log and the feed's injuries[] keep working
    assert injury.log_latency(con, now=NOW + dt.timedelta(hours=1)) >= 1
    doc = feed.build(con, feed_cfg(), NOW + 5 * M)
    assert feed.validate(doc) == [] and doc["injuries"][0]["player"] == "Xavier Star"
    assert not [s for s in doc["suggestions"] if s["strategy"] == "injury_latency"]


def test_injury_latency_rows_logged_before_retirement_are_not_published(con):
    ch = injury_change(con)
    on = feed_cfg(enable_injury_latency=True)
    alerts = injury.process_changes(con, [ch], on)
    assert alerts[0]["actionable"] is True and "model edge" in injury.to_markdown(alerts)
    assert con.execute("SELECT count(*) FROM paper_trades WHERE strategy = 'injury_latency'").fetchone()[0] >= 1
    assert [s for s in feed.suggestions(con, on, NOW + 5 * M) if s["strategy"] == "injury_latency"]
    assert not [s for s in feed.suggestions(con, feed_cfg(), NOW + 5 * M) if s["strategy"] == "injury_latency"]
    assert not [s for s in feed.suggestions(con, config.Config(), NOW + 5 * M) if s["strategy"] == "injury_latency"]
    # alerts stored before the flag existed (no "actionable" key) read as they were written: picks
    legacy = [{k: v for k, v in alerts[0].items() if k != "actionable"}]
    assert "model edge" in injury.to_markdown(legacy)


def test_enabled_injury_latency_logs_start_time_and_obeys_the_class_bars(con):
    """Opt-in path: a model-fair pick is judged on its class bar (a prop Over needs 5%) and logs the event's start;
    a model fair has no de-vig behind it, so the three de-vig EVs stay NULL."""
    _team(con)
    con.execute(ni.DDL)
    ch = ni._change(con, NOW, "nba_report", dt.date(2026, 12, 2), "BBB@AAA", "AAA", "Xavier Star", "Questionable",
                    "Out", "Injury", "")
    book_at = NOW + 2 * M
    db.insert_prices(con, [_prop("pinnacle", "over", am(-110), 19.5, book_at),
                           _prop("pinnacle", "under", am(-110), 19.5, book_at)])
    ctx = injury.process_changes(con, [ch], config.Config())                    # context only: read the model's P(over)
    yan = next(t for t in ctx[0]["teammates"] if t["player"] == "Yan Wing")
    p_over = next(v for v in yan["props"] if v["line"] == 19.5)["model_p_over"]
    db.insert_prices(con, [_prop(BOOK, "over", at_ev(p_over, 0.03), 19.5, book_at + M)])   # +3% by the model
    cfg = config.Config()
    cfg.scan.enable_injury_latency = True
    con.execute("DELETE FROM injury_alerts")
    injury.process_changes(con, [ch], cfg)
    assert con.execute("SELECT count(*) FROM paper_trades").fetchone()[0] == 0   # under the 5% prop-Over bar
    cfg.scan.prop_over_min_edge = 0.02
    con.execute("DELETE FROM injury_alerts")
    injury.process_changes(con, [ch], cfg)
    got = con.execute("""SELECT strategy, book, selection_code, line, edge, start_time, ev_mult, ev_power, ev_shin,
                                hold_reason, pilot FROM paper_trades""").fetchall()
    assert len(got) == 1
    strategy, book, sel, line, edge, start, *rest = got[0]
    assert (strategy, book, sel, line) == ("injury_latency", BOOK, "over", 19.5) and edge == pytest.approx(0.03)
    assert start == INJURY_NOW + dt.timedelta(hours=7) and rest == [None] * 5


# ---------------------------------------------------------------- Kalshi-exact pilot

ANCHOR = pin("moneyline", (-150, 130), sels=("DEN", "PHI"))   # Pinnacle has the game, not these lines


def pilot_cfg(**kw):
    cfg = feed_cfg(edge_requires_sharp=True)                   # the hold the pilot lifts
    cfg.kalshi_pilot = KalshiPilot(enabled=True, **kw)
    return cfg


def seed_pilot(con, ev_total=0.04, ev_spread=0.05, ts=None):
    db.insert_prices(con, [dataclasses.replace(r, ts=ts or r.ts) for r in ANCHOR] + kalshi_total(0.50, ts=ts)
                     + kalshi_spread(0.50, ts=ts)
                     + [row(BOOK, "total", "over", at_ev(0.5, ev_total), 228.5, ts=ts),
                        row(BOOK, "spread", "DEN", at_ev(0.5, ev_spread), -3.5, ts=ts)])


PILOT_PICK = dict(league="nba", market="total", basis="exact", quality="exchange", books=["kalshi"], ev=0.04,
                  decimal=2.08)


def test_pilot_tag_criteria():
    on = KalshiPilot(enabled=True)

    def tag(pc=on, **kw):
        return bars.pilot_tag(pc, **{**PILOT_PICK, **kw})

    assert tag() == "kalshi_exact_100"
    assert tag(KalshiPilot()) is None                                   # off by default
    assert tag(ev=0.0325) == "kalshi_exact_100" and tag(ev=0.0324) is None       # >= +3.25% EV
    assert tag(decimal=2.20) == "kalshi_exact_100" and tag(decimal=2.21) is None  # <= +120
    assert tag(basis="interpolated 227.5..229.5") is None               # Kalshi-EXACT: the line itself, not between two
    assert tag(books=["polymarket"]) is None                            # an exchange fair without Kalshi
    assert tag(books=["kalshi", "polymarket"]) == "kalshi_exact_100"
    assert tag(quality="sharp", books=["kalshi", "pinnacle"]) is None   # a sharp-book fair is a core edge, not the pilot
    assert tag(quality="thin") is None
    assert tag(league="ncaab") is None and tag(market="moneyline") is None and tag(market="player_points") is None
    assert tag(market="spread") == "kalshi_exact_100"
    wide = KalshiPilot(True, "k200", 0.02, 2.5, 5.0, 200, ("nba", "ncaab"), ("moneyline",))
    assert tag(wide, league="ncaab", market="moneyline", ev=0.02, decimal=2.5) == "k200"


def test_pilot_is_off_by_default_and_exchange_fairs_stay_on_the_watchlist(con):
    seed_pilot(con)
    flags, watch, stats = scan(con, feed_cfg(edge_requires_sharp=True))
    assert flags == [] and stats["pilot"] == [] and stats["holds"] == {"exchange_only": 2}
    assert {(f.market, f.tier, f.hold, f.pilot) for f in watch} == {("total", "watch", "exchange_only", None),
                                                                    ("spread", "watch", "exchange_only", None)}
    run(con, feed_cfg(edge_requires_sharp=True))
    assert trades(con, "strategy, pilot") == [("edge_watch", None), ("edge_watch", None)]


def test_pilot_only_lifts_the_exchange_only_hold_so_it_is_idle_without_it(con):
    """With scan.edge_requires_sharp off (the default) an exchange-quality fair is an ordinary edge: there is no
    hold for the pilot to lift, and nothing is tagged."""
    seed_pilot(con)
    cfg = feed_cfg()
    cfg.kalshi_pilot = KalshiPilot(enabled=True)
    flags, watch, stats = scan(con, cfg)
    assert stats["pilot"] == [] and watch == []
    assert {(f.market, f.tier, f.pilot) for f in flags} == {("total", "edge", None), ("spread", "edge", None)}


def test_pilot_picks_get_their_own_tier_strategy_tag_and_flat_stake(con):
    seed_pilot(con)
    cfg = pilot_cfg()
    flags, watch, stats, new = run(con, cfg, alert=True)
    assert flags == [] and watch == []                                  # never mixed into the core edges
    pilot = stats["pilot"]
    assert {(f.market, f.tier, f.pilot, f.hold, f.stake, f.fair_quality) for f in pilot} == {
        ("total", "pilot", "kalshi_exact_100", None, 5.0, "exchange"),
        ("spread", "pilot", "kalshi_exact_100", None, 5.0, "exchange")}
    assert all(f.trade_id.startswith("kp_") and f.fair_books == ["kalshi"] and f.fair_basis == "exact" for f in pilot)
    assert all("pilot kalshi_exact_100: flat $5" in f.stake_note for f in pilot)
    assert {f.trade_id for f in new} == {f.trade_id for f in pilot}
    rows = trades(con, "strategy, pilot, stake, hold_reason, book, edge")
    assert [r[:5] for r in rows] == [("kalshi_exact_pilot", "kalshi_exact_100", 5.0, None, BOOK)] * 2
    assert sorted(r[5] for r in rows) == pytest.approx([0.04, 0.05])
    assert con.execute("SELECT kind, count(*) FROM alerts GROUP BY 1").fetchall() == [("pilot", 2)]
    assert con.execute("SELECT count(*) FROM paper_trades WHERE strategy = 'edge_scan'").fetchone()[0] == 0
    # a re-run sees the same picks at the same prices: no new rows, no second alert
    _, _, _, again = run(con, cfg, NOW + M, alert=True)
    assert again == [] and con.execute("SELECT count(*) FROM paper_trades").fetchone()[0] == 2
    # the same pick at a new price is a new paper row (as for every strategy here) but not a second alert
    db.insert_prices(con, [row(BOOK, "spread", "DEN", at_ev(0.5, 0.06), -3.5, ts=NOW + 2 * M)])
    _, _, _, again = run(con, cfg, NOW + 3 * M, alert=True)
    assert again == [] and con.execute("SELECT kind, count(*) FROM alerts GROUP BY 1").fetchall() == [("pilot", 2)]
    assert con.execute("SELECT count(*) FROM paper_trades WHERE strategy = 'kalshi_exact_pilot'").fetchone()[0] == 3
    md = edges.to_markdown(new, 2, "Kalshi-exact pilot alerts [kalshi_exact_100]", "; flat $5")
    assert md.startswith("**Kalshi-exact pilot alerts [kalshi_exact_100]** (estimates; 2 of 2 flags; flat $5):")
    assert edges.to_markdown([], 0, "Kalshi-exact pilot alerts [kalshi_exact_100]").startswith(
        "No new kalshi-exact pilot alerts")
    assert edges.to_markdown([], 3) == "No new edge alerts (3 flags paper-logged)."   # the default title is unchanged


def test_pilot_limits_ev_price_and_scope(con):
    cfg = pilot_cfg()
    seed_pilot(con, ev_total=0.03, ev_spread=0.0326)                    # 3.0% is under the pilot's 3.25%
    _, watch, stats = scan(con, cfg)
    assert [f.market for f in stats["pilot"]] == ["spread"]
    assert [(f.market, f.hold) for f in watch] == [("total", "exchange_only")]
    # a price above +120 is outside the pilot even at a big EV
    db.insert_prices(con, [*kalshi_total(0.47, 231.5), row(BOOK, "total", "over", 2.3, 231.5)])   # +8% at +130
    _, watch, stats = scan(con, cfg)
    assert 231.5 not in {f.line for f in stats["pilot"]}
    assert ("exchange_only", 231.5) in {(f.hold, f.line) for f in watch}
    # an interpolated fair (no Kalshi rung at the book's own line) is not Kalshi-exact
    db.insert_prices(con, [*kalshi_total(0.47, 229.5), row(BOOK, "total", "over", at_ev(0.5, 0.06), 229.0)])
    _, watch, stats = scan(con, cfg)
    assert 229.0 not in {f.line for f in stats["pilot"]}
    assert [f.fair_basis for f in watch if f.line == 229.0] == ["interpolated 228.5..229.5"]


def test_pilot_scope_is_league_and_market(con):
    cfg = pilot_cfg()
    key = "ncaab:2026-12-02:duke~unc"
    db.insert_prices(con, [dataclasses.replace(r, event_key=key, league="ncaab", selection=s)
                           for r, s in zip(ANCHOR, ("duke", "unc"), strict=True)]
                     + kalshi_total(0.50, key=key, league="ncaab")
                     + [row(BOOK, "total", "over", at_ev(0.5, 0.05), 228.5, key=key, league="ncaab")])
    _, watch, stats = scan(con, cfg)
    assert stats["pilot"] == [] and [(f.league, f.hold) for f in watch] == [("ncaab", "exchange_only")]
    cfg.kalshi_pilot.leagues = ("nba", "ncaab")
    assert [f.league for f in scan(con, cfg)[2]["pilot"]] == ["ncaab"]


def test_pilot_lifts_the_exchange_only_hold_and_no_other(con):
    """A pick another rule would hold anyway (an open sweep's floor, the injury-news guard) is not a pilot pick."""
    seed_pilot(con, ev_total=0.04, ev_spread=0.07)
    cfg = pilot_cfg()
    cfg.scan.sweeps = (Sweep("strict", dt.time(0, 0), dt.time(23, 59), 0.06),)  # open now, floor above the pilot's
    _, watch, stats = scan(con, cfg)
    assert [f.market for f in stats["pilot"]] == ["spread"]                     # +7% clears the sweep's 6%
    assert [(f.market, f.hold, f.pilot, f.tier) for f in watch] == [("total", "exchange_only", None, "watch")]
    assert stats["holds"] == {"exchange_only": 1}
    # the pilot widened to props: one in a game with fresh injury news stays held
    cfg = pilot_cfg(markets=("player_points",))
    who = "Jamal Murray"
    db.insert_prices(con, [dataclasses.replace(exch("kalshi", "player_points", s, 0.5, 20.5), participant=who)
                           for s in ("over", "under")]
                     + [row(BOOK, "player_points", "under", at_ev(0.5, 0.04), 20.5, who)])
    assert [f.market for f in scan(con, cfg)[2]["pilot"]] == ["player_points"]
    news(con, 10)
    _, watch, stats = scan(con, cfg)
    assert stats["pilot"] == []
    assert ("player_points", "exchange_only") in {(f.market, f.hold) for f in watch}


def test_a_sharp_book_price_on_the_line_makes_it_a_core_edge_not_a_pilot_pick(con):
    seed_pilot(con)
    db.insert_prices(con, pin("total", line=228.5))                     # Pinnacle now quotes the total itself
    flags, _, stats, _ = run(con, pilot_cfg())
    assert [(f.market, f.tier, f.fair_quality, f.pilot) for f in flags] == [("total", "edge", "sharp", None)]
    assert [f.market for f in stats["pilot"]] == ["spread"]
    assert trades(con, "strategy, market, pilot") == [("edge_scan", "total", None),
                                                      ("kalshi_exact_pilot", "spread", "kalshi_exact_100")]


def test_pilot_closes_itself_after_max_picks(con):
    seed_pilot(con)
    cfg = pilot_cfg(max_picks=1)
    _, _, stats, new = run(con, cfg, alert=True)
    assert len(new) == 1 and new[0].market == "spread"                  # best first: the 5% pick takes the last slot
    assert trades(con, "strategy, market, pilot, hold_reason") == [
        ("edge_watch", "total", None, "exchange_only"),                 # the cohort is full: back to the watchlist
        ("kalshi_exact_pilot", "spread", "kalshi_exact_100", None)]
    over = next(f for f in stats["pilot"] if f.market == "total")
    assert (over.tier, over.pilot, over.hold) == ("watch", None, "exchange_only") and over.trade_id.startswith("ew_")
    # the pick already in the cohort stays a pilot pick at its next price; nothing new is tagged or alerted
    seed_pilot(con, ev_total=0.045, ev_spread=0.055, ts=NOW + 9 * M)
    _, _, _, new = run(con, cfg, NOW + 10 * M, alert=True)
    assert new == [] and con.execute(
        "SELECT strategy, market, count(*) FROM paper_trades GROUP BY 1, 2 ORDER BY 1").fetchall() == [
            ("edge_watch", "total", 2), ("kalshi_exact_pilot", "spread", 2)]
    assert con.execute("SELECT count(DISTINCT line) FROM paper_trades WHERE pilot = 'kalshi_exact_100'").fetchone()[0] == 1
    # max_picks = 0: no cap
    con.execute("DELETE FROM paper_trades")
    run(con, pilot_cfg(max_picks=0), NOW + 10 * M)
    assert trades(con, "strategy") == [("kalshi_exact_pilot",)] * 2


def test_feed_publishes_pilot_picks_under_their_own_strategy_only_while_enabled(con):
    seed_pilot(con)
    cfg = pilot_cfg()
    run(con, cfg)
    doc = feed.build(con, cfg, NOW + M)
    assert feed.validate(doc) == []
    sugs = doc["suggestions"]
    assert {(s["strategy"], s["tier"], s["stake"], s["status"]) for s in sugs} == {
        ("kalshi_exact_pilot", "edge", 5.0, "live")}
    assert len(sugs) == 2 and all(s["id"].startswith("kp_") for s in sugs)
    # pilot switched off: its rows are no longer published, and the picks are plain exchange-only watch rows again
    off = feed_cfg(edge_requires_sharp=True)
    assert feed.suggestions(con, off, NOW + M) == []
    assert feed.suggestions(con, config.Config(), NOW + M) == []        # the code defaults publish none of it
    seed_pilot(con, ts=NOW + 4 * M)
    run(con, off, NOW + 5 * M)
    assert {(s["strategy"], s["tier"]) for s in feed.suggestions(con, off, NOW + 6 * M)} == {("edge_watch", "watch")}
    # re-enabled: the pilot rows are published again
    assert {s["strategy"] for s in feed.suggestions(con, cfg, NOW + 6 * M)} == {"kalshi_exact_pilot", "edge_watch"}


# ---------------------------------------------------------------- bookkeeping: migration + logged columns

NEW_COLUMNS = {"start_time": "TIMESTAMP WITH TIME ZONE", "ev_mult": "DOUBLE", "ev_power": "DOUBLE", "ev_shin": "DOUBLE",
               "hold_reason": "VARCHAR", "pilot": "VARCHAR"}


def columns(con, table="paper_trades"):
    return {r[0]: r[1] for r in con.execute(
        "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = ?", [table]).fetchall()}


def test_migration_adds_the_columns_without_touching_existing_rows(tmp_path):
    path = tmp_path / "old.duckdb"
    old = duckdb.connect(str(path))
    old.execute(db.SCHEMA)                                               # the tables as first created: no new columns
    assert not set(NEW_COLUMNS) & set(columns(old))
    old.execute("""INSERT INTO paper_trades (trade_id, flagged_at, strategy, league, event_key, market, selection_code,
                       line, price_taken, fair_prob_at_bet, edge, stake, clv, result, notes)
                   VALUES ('es_old', TIMESTAMPTZ '2026-12-01 20:00:00+00', 'edge_scan', 'nba', ?, 'total', 'over',
                           228.5, 1.95, 0.53, 0.0335, 5, 0.012, 'win', 'quality=sharp')""", [KEY])
    before = old.execute("SELECT * FROM paper_trades").fetchall()
    before_cols = list(columns(old))
    old.close()

    con = db.connect(path)
    cols = columns(con)
    assert {c: cols[c] for c in NEW_COLUMNS} == NEW_COLUMNS
    assert list(cols)[:len(before_cols)] == before_cols                   # appended; nothing renamed or dropped
    row_ = con.execute(f"SELECT {', '.join(before_cols)} FROM paper_trades").fetchall()
    assert [tuple(r[:len(before[0])]) for r in row_] == before            # every old value intact
    assert con.execute(f"SELECT {', '.join(NEW_COLUMNS)} FROM paper_trades").fetchone() == (None,) * len(NEW_COLUMNS)
    con.close()
    for _ in range(2):                                                   # idempotent: re-running changes nothing
        con = db.connect(path)
        assert columns(con) == cols and con.execute("SELECT count(*) FROM paper_trades").fetchone()[0] == 1
        con.close()


def test_migrations_are_additive_and_idempotent_statements():
    new = [m for m in db.MIGRATIONS if any(f" {c} " in m for c in NEW_COLUMNS)]
    assert len(new) == len(NEW_COLUMNS)
    assert all(m.startswith("ALTER TABLE paper_trades ADD COLUMN IF NOT EXISTS ") for m in new)
    assert not any(w in m.upper() for m in db.MIGRATIONS for w in ("DROP", "DELETE", "UPDATE", "RENAME"))


def test_paper_trade_logs_start_time_three_devig_evs_and_hold(con):
    pinn = [am(-160), am(140)]
    price = at_ev(devig.multiplicative(pinn)[0], 0.03)
    db.insert_prices(con, pin("moneyline", (-160, 140), sels=("DEN", "PHI")) + pin("player_points", line=20.5, part="Jamal Murray")
                     + [row(BOOK, "moneyline", "DEN", price),
                        row(BOOK, "player_points", "over", at_ev(0.5, 0.03), 20.5, "Jamal Murray")])
    flags, watch, _, _ = run(con)
    f, w = flags[0], watch[0]
    want = {m: odds.ev(devig.devig(pinn, m)[0], price) for m in bars.DEVIG_METHODS}
    assert (f.ev_mult, f.ev_power, f.ev_shin) == pytest.approx((want["multiplicative"], want["power"], want["shin"]))
    assert f.ev_mult == pytest.approx(0.03) and f.ev_power > f.ev_mult and f.start_time == START
    assert (f.bar, f.bar_rule, f.hold) == (0.02, "core", None) and (w.bar, w.bar_rule, w.hold) == (0.05, "prop_over", "below_bar")
    cols = "start_time, edge, ev_mult, ev_power, ev_shin, hold_reason, pilot, book"
    edge_row = con.execute(f"SELECT {cols} FROM paper_trades WHERE strategy = 'edge_scan'").fetchone()
    assert edge_row[0] == START and edge_row[1] == pytest.approx(f.edge)
    assert edge_row[2:5] == pytest.approx((f.ev_mult, f.ev_power, f.ev_shin))
    assert edge_row[5:] == (None, None, BOOK)
    watch_row = con.execute(f"SELECT {cols} FROM paper_trades WHERE strategy = 'edge_watch'").fetchone()
    assert watch_row[0] == START and watch_row[2:5] == pytest.approx((0.03, 0.03, 0.03))   # symmetric market: one fair
    assert watch_row[5:] == ("below_bar", None, BOOK)
    assert con.execute("SELECT notes FROM paper_trades WHERE strategy = 'edge_scan'").fetchone()[0] == "quality=sharp"


def test_a_rescan_at_the_same_price_keeps_the_first_flags_row(con):
    db.insert_prices(con, [*pin("total", line=228.5), row(BOOK, "total", "over", at_ev(0.5, 0.04), 228.5)])
    run(con)
    cols = "flagged_at, start_time, ev_mult, ev_power, ev_shin, edge, price_taken"
    first = con.execute(f"SELECT {cols} FROM paper_trades").fetchall()
    assert len(first) == 1 and first[0][2:5] == pytest.approx((0.04, 0.04, 0.04))
    db.insert_prices(con, pin("total", line=228.5, ts=NOW + 4 * M))      # the fair is re-quoted, the price stands
    run(con, now=NOW + 5 * M)
    assert con.execute(f"SELECT {cols} FROM paper_trades").fetchall() == first   # CLV grades the first flag


def test_backfill_start_times_fills_only_nulls(con):
    db.insert_prices(con, [*pin("total", line=228.5), row(BOOK, "total", "over", 2.0, 228.5, key="nba:2026-12-02:BOS~NYK")])
    con.execute("UPDATE odds_snapshots SET start_time = ? WHERE book <> 'pinnacle'", [START + 5 * M])
    kept = START - dt.timedelta(days=1)
    for tid, key, st in (("a", KEY, None), ("b", "nba:2026-12-02:BOS~NYK", None), ("c", KEY, kept),
                         ("d", "nba:2026-12-02:LAL~GSW", None)):
        con.execute("""INSERT INTO paper_trades (trade_id, flagged_at, strategy, event_key, market, selection_code,
                       price_taken, start_time) VALUES (?, ?, 'edge_scan', ?, 'total', 'over', 1.95, ?)""",
                    [tid, NOW, key, st])
    assert db.backfill_start_times(con) == 2
    assert dict(con.execute("SELECT trade_id, start_time FROM paper_trades").fetchall()) == {
        "a": START,              # the sharp anchor's start
        "b": START + 5 * M,      # no sharp row for the event: any source's
        "c": kept,               # already set: never overwritten
        "d": None}               # no snapshot for the event: stays NULL
    assert db.backfill_start_times(con) == 0                             # safe to re-run


def test_replay_logs_the_same_bookkeeping_columns(con):
    db.insert_prices(con, [*pin("total", line=228.5), row(BOOK, "total", "over", at_ev(0.5, 0.04), 228.5)])
    con.execute(replay.DDL)                                              # a table created before the columns existed
    out = replay.run(con, config.Config(), NOW - 5 * M, NOW, times=[NOW], grade=False)
    assert out["flags"] == 1
    got = con.execute("SELECT start_time, ev_mult, ev_power, ev_shin, book FROM backtest_trades").fetchone()
    assert got[0] == START and got[1:4] == pytest.approx((0.04, 0.04, 0.04)) and got[4] == BOOK
    assert replay.run(con, config.Config(), NOW - 5 * M, NOW, times=[NOW], grade=False)["flags"] == 1  # re-runnable
    assert con.execute("SELECT count(*) FROM paper_trades").fetchone()[0] == 0   # a replay never touches the live log


# ---------------------------------------------------------------- feed: boosts need their bar

def test_feed_boosts_need_the_boost_bar(con):
    import json
    from dataclasses import asdict

    for aid, fair in (("strong", 0.48), ("thin", 0.44), ("negative", 0.40)):   # +10.4%, +1.2%, -8% at 2.30
        ev = bst.evaluate(2.0, 0.30, [bst.Leg(f"{aid} leg", fair, "consensus sharp (exact)", event_key=KEY)], 25)
        con.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?)",
                    [aid, NOW, "boost", KEY, ev.ev_independent, json.dumps(asdict(ev) | {"name": aid}, default=str)])
    assert [b["id"] for b in feed.boosts(con, config.Config(), NOW + M)] == ["strong"]
    cfg = config.Config()
    cfg.scan.boost_min_edge = 0.01
    assert {b["id"] for b in feed.boosts(con, cfg, NOW + M)} == {"strong", "thin"}
    cfg.scan.boost_min_edge = 0.0
    assert {b["id"] for b in feed.boosts(con, cfg, NOW + M)} == {"strong", "thin"}   # still +EV only


# ---------------------------------------------------------------- CLI

def test_scan_cli_reports_holds_and_pilot(tmp_path, monkeypatch):
    import json

    from typer.testing import CliRunner

    from bk_lab import cli

    cfg_path = tmp_path / "lab.toml"
    cfg_path.write_text('[scan]\nedge_requires_sharp = true\n[kalshi_pilot]\nenabled = true\n'
                        f'[books.inbox]\nadapter = "file_inbox"\nbook = "{BOOK}"\ninbox = "{tmp_path / "inbox"}"\n')
    monkeypatch.setenv("BK_CONFIG", str(cfg_path))
    monkeypatch.setenv("BK_DB", str(tmp_path / "t.duckdb"))
    monkeypatch.setattr(cli, "_refresh_feed", lambda con, push=False: None)   # no feed write, no push from a test
    now = dt.datetime.now(dt.UTC)
    start = now + dt.timedelta(hours=3)
    key = f"nba:{start.astimezone(ET).date()}:DEN~PHI"

    def fix(rows):
        return [dataclasses.replace(r, ts=now - M, start_time=start, event_key=key) for r in rows]

    con = db.connect(tmp_path / "t.duckdb")
    db.insert_prices(con, fix(ANCHOR + kalshi_total(0.50) + pin("player_points", line=20.5, part="Jamal Murray") + [
        row(BOOK, "total", "over", at_ev(0.5, 0.04), 228.5),
        row(BOOK, "player_points", "over", at_ev(0.5, 0.045), 20.5, "Jamal Murray")]))
    con.close()
    res = CliRunner().invoke(cli.app, ["scan", "--json"])
    assert res.exit_code == 0, res.output
    out = json.loads(res.output[res.output.index("{"):])
    assert out["n_flags"] == 0 and out["n_watch"] == 1 and out["coverage"]["holds"] == {"below_bar": 1}
    assert out["pilot"]["tag"] == "kalshi_exact_100" and out["pilot"]["n_flags"] == 1
    assert [a["pilot"] for a in out["pilot"]["alerts"]] == ["kalshi_exact_100"]
    con = db.connect(tmp_path / "t.duckdb")
    assert trades(con, "strategy, pilot, hold_reason") == [("edge_watch", None, "below_bar"),
                                                           ("kalshi_exact_pilot", "kalshi_exact_100", None)]
    con.close()
    res = CliRunner().invoke(cli.app, ["scan", "--scheduled"])
    assert res.exit_code == 0 and "held at watch below_bar=1; pilot kalshi_exact_100 1" in res.output
    res = CliRunner().invoke(cli.app, ["backfill-start-times"])
    assert res.exit_code == 0 and "start_time filled on 0 paper trades" in res.output
