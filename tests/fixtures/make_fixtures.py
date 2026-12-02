"""Generate the synthetic test fixtures in this directory.

Everything here is INVENTED: team names are public facts, but every price, quote, player name, injury status and box
score is made up so the repo ships no captured odds, league PDFs or third-party payloads. The JSON shapes mimic what
the adapters read (Pinnacle guest API, Kalshi, Polymarket, ESPN scoreboard/summary); the injury PDFs mimic the column
layout of the official injury report.

    uv run --with reportlab python tests/fixtures/make_fixtures.py

The generated files are committed, so reportlab is only needed if you regenerate them.
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).parent


def dump(name: str, obj) -> None:
    (HERE / name).write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")


# --------------------------------------------------------------------------------------------- Pinnacle
def pinnacle() -> None:
    def team(alignment, name, order):
        return {"alignment": alignment, "name": name, "order": order}

    events = [(9001, "Detroit Pistons", "Memphis Grizzlies", "2026-12-03T00:00:00Z", -250, 210, -6.5, 216.5),
              (9002, "Philadelphia 76ers", "Denver Nuggets", "2026-12-03T00:30:00Z", 160, -180, 4.5, 228.0)]
    matchups, markets = [], []
    for mid, home, away, start, ml_h, ml_a, spr, tot in events:
        parts = [team("home", home, 1), team("away", away, 0)]
        matchups.append({"id": mid, "type": "matchup", "units": "Regular", "parentId": None, "isLive": False,
                         "startTime": start, "participants": parts})
        cut = start.replace("Z", "+00:00")

        def mk(key, typ, period, prices, mid=mid, cut=cut, **kw):
            markets.append({"cutoffAt": cut, "isAlternate": False, "key": key, "limits": [{"amount": 1000,
                            "type": "maxRiskStake"}], "matchupId": mid, "period": period, "prices": prices,
                            "status": "open", "type": typ, **kw})

        mk("s;0;m", "moneyline", 0, [{"designation": "home", "price": ml_h}, {"designation": "away", "price": ml_a}])
        mk("s;1;m", "moneyline", 1, [{"designation": "home", "price": ml_h + 20}, {"designation": "away",
                                                                                       "price": ml_a - 25}])
        mk(f"s;0;s;{spr}", "spread", 0, [{"designation": "home", "points": spr, "price": -108},
                                         {"designation": "away", "points": -spr, "price": -104}])
        mk(f"s;0;ou;{tot}", "total", 0, [{"designation": "over", "points": tot, "price": -107},
                                         {"designation": "under", "points": tot, "price": -103}])
        for side, pts in (("home", 108.5), ("away", 107.5)):
            mk(f"s;0;tt;{pts};{side}", "team_total", 0, [{"designation": "over", "points": pts, "price": -112},
                                                         {"designation": "under", "points": pts, "price": -108}],
               side=side)
        markets.append({"cutoffAt": cut, "isAlternate": True, "key": "s;0;tt;105.5;home", "limits": [{"amount": 500,
                        "type": "maxRiskStake"}], "matchupId": mid, "period": 0, "prices": [
                            {"designation": "over", "points": 105.5, "price": -140},
                            {"designation": "under", "points": 105.5, "price": 118}], "side": "home",
                        "status": "open", "type": "team_total"})
    props = [(9101, 9001, "Alex Example Total Points", "Points", 21.5, -118, -104),
             (9102, 9002, "Sam Sample Total Threes Made", "Threes Made", 2.5, 112, -148)]
    for pid, parent, desc, units, line, over, under in props:
        par = next(m for m in matchups if m["id"] == parent)
        matchups.append({"id": pid, "type": "special", "units": units, "parentId": parent, "isLive": False,
                         "special": {"category": "Player Props", "description": desc},
                         "startTime": par["startTime"],
                         "participants": [{"alignment": "neutral", "id": pid * 10 + 1, "name": "Over", "order": 0},
                                          {"alignment": "neutral", "id": pid * 10 + 2, "name": "Under", "order": 0}],
                         "parent": {"id": parent, "startTime": par["startTime"], "participants": par["participants"]}})
        markets.append({"cutoffAt": par["startTime"], "key": "s;0;ou", "limits": [{"amount": 250,
                        "type": "maxRiskStake"}], "matchupId": pid, "period": 0, "prices": [
                            {"participantId": pid * 10 + 1, "points": line, "price": over},
                            {"participantId": pid * 10 + 2, "points": line, "price": under}], "type": "total"})
    dump("pinnacle_matchups.json", matchups)
    dump("pinnacle_markets.json", markets)


# --------------------------------------------------------------------------------------------- Kalshi
def kalshi() -> None:
    def ev(series, name="DENPHI", title="Denver vs Philadelphia"):
        return {"event_ticker": f"{series}-26DEC02{name}", "series_ticker": series, "title": title}

    def mkt(series, suffix, title, sub, yb, ya, nb, na, strike=None, vol="1500.00"):
        d = {"event_ticker": f"{series}-26DEC02DENPHI", "ticker": f"{series}-26DEC02DENPHI-{suffix}",
             "title": title, "yes_sub_title": sub, "status": "active", "volume_fp": vol,
             "yes_bid_dollars": yb, "yes_ask_dollars": ya, "no_bid_dollars": nb, "no_ask_dollars": na}
        if strike is not None:
            d["floor_strike"] = strike
        return d

    out = {}
    e = ev("KXNBAGAME"); e["markets"] = [
        mkt("KXNBAGAME", "DEN", "Denver wins", "Denver", "0.5400", "0.5500", "0.4400", "0.4600"),
        mkt("KXNBAGAME", "PHI", "Philadelphia wins", "Philadelphia", "0.4400", "0.4600", "0.5400", "0.5500")]
    out["KXNBAGAME"] = [e]
    e = ev("KXNBASPREAD"); e["markets"] = [
        mkt("KXNBASPREAD", "PHI4", "Philadelphia wins by over 3.5 points", "Philadelphia wins by over 3.5 points",
            "0.4000", "0.4200", "0.5800", "0.6000", 3.5),
        mkt("KXNBASPREAD", "PHI7", "Philadelphia wins by over 6.5 points", "Philadelphia wins by over 6.5 points",
            "0.2800", "0.3000", "0.7000", "0.7200", 6.5)]
    out["KXNBASPREAD"] = [e]
    e = ev("KXNBATOTAL"); e["markets"] = [
        mkt("KXNBATOTAL", "225", "Full Game: Over 225.5 points scored", "Over 225.5 points",
            "0.5100", "0.5300", "0.4700", "0.4900", 225.5),
        mkt("KXNBATOTAL", "230", "Full Game: Over 230.5 points scored", "Over 230.5 points",
            "0.3300", "0.3500", "0.6500", "0.6700", 230.5)]
    out["KXNBATOTAL"] = [e]
    e = ev("KXNBAPTS"); e["markets"] = [
        mkt("KXNBAPTS", "PHIAEXAMPLE1-10", "Alex Example: 10+ points", "Alex Example: 10+",
            "0.8500", "0.8700", "0.1300", "0.1500", 9.5, vol="22.00")]
    out["KXNBAPTS"] = [e]
    dump("kalshi_events.json", out)


# --------------------------------------------------------------------------------------------- Polymarket
def polymarket() -> None:
    def m(mid, typ, outcomes, bid, ask, line, question, liq=5000.0):
        return {"id": mid, "sportsMarketType": typ, "outcomes": json.dumps(outcomes), "bestBid": bid,
                "bestAsk": ask, "line": line, "question": question, "gameStartTime": "2026-12-03 00:00:00+00",
                "liquidityNum": liq, "closed": False, "active": True,
                "outcomePrices": json.dumps([str(round((bid + ask) / 2, 3)), str(round(1 - (bid + ask) / 2, 3))])}

    ev = {"id": "pm9001", "slug": "nba-mem-det-2026-12-02", "title": "Grizzlies vs. Pistons",
          "endDate": "2026-12-03T00:00:00Z", "markets": [
              m("pm1", "moneyline", ["Grizzlies", "Pistons"], 0.30, 0.31, None, "Grizzlies vs. Pistons"),
              m("pm2", "spreads", ["Pistons", "Grizzlies"], 0.47, 0.48, -6.5, "Spread: Pistons (-6.5)"),
              m("pm3", "totals", ["Over", "Under"], 0.50, 0.52, 216.5, "Grizzlies vs. Pistons: O/U 216.5"),
              m("pm4", "team_totals", ["Over", "Under"], 0.48, 0.52, 105.5, "Grizzlies Team Total: O/U 105.5"),
              m("pm5", "points", ["Yes", "No"], 0.44, 0.46, 20.5, "Sam Sample: Points O/U 20.5"),
              m("pm6", "first_half_spreads", ["Pistons", "Grizzlies"], 0.45, 0.48, -3.5, "1H Spread: Pistons (-3.5)"),
              m("pm7", "q1_totals", ["Over", "Under"], 0.45, 0.49, 54.5, "Grizzlies vs. Pistons: 1Q O/U 54.5"),
              m("pm8", "basketball_odd_even", ["Odd", "Even"], 0.48, 0.52, None, "Grizzlies vs. Pistons: Odd/Even")]}
    dump("polymarket_events.json", [ev])


# --------------------------------------------------------------------------------------------- ESPN
def espn() -> None:
    def comp(eid, date, home, away, state, detail, odds, soccer=False):
        def t(side, code, name):
            return {"homeAway": side, "score": "0", "team": {"abbreviation": code, "displayName": name,
                                                              "name": name.split()[-1], "location": name}}
        status = {"type": {"state": state, "detail": detail, "description": "Scheduled"}}
        return {"id": eid, "date": date, "name": f"{away[1]} at {home[1]}", "status": status,
                "competitions": [{"id": eid, "date": date, "status": status,
                                  "competitors": [t("home", *home), t("away", *away)], "odds": odds}]}

    def blk(odds, line=None):
        d = {"odds": odds}
        if line is not None:
            d["line"] = line
        return d

    nba_odds = [{"provider": {"id": "100", "name": "ExampleBook", "displayName": "ExampleBook"},
                 "moneyline": {"home": {"open": blk("-230"), "close": blk("-240")},
                               "away": {"open": blk("+190"), "close": blk("+200")}},
                 "pointSpread": {"home": {"open": blk("-110", "-6.0"), "close": blk("-112", "-6.5")},
                                 "away": {"open": blk("-110", "+6.0"), "close": blk("-108", "+6.5")}},
                 "total": {"over": {"open": blk("-110", "o217.5"), "close": blk("-115", "o218.5")},
                           "under": {"open": blk("-110", "u217.5"), "close": blk("-105", "u218.5")}}}]
    dump("espn_nba.json", {"events": [
        comp("900001", "2026-12-03T00:00Z", ("DET", "Detroit Pistons"), ("MEM", "Memphis Grizzlies"), "pre",
             "Wed, December 2nd at 7:00 PM EST", nba_odds),
        comp("900002", "2026-12-03T00:30Z", ("PHI", "Philadelphia 76ers"), ("DEN", "Denver Nuggets"), "pre",
             "Wed, December 2nd at 7:30 PM EST", [])]})
    epl_odds = [{"provider": {"id": "100", "name": "ExampleBook", "displayName": "ExampleBook"},
                 "drawOdds": {"moneyLine": 260},
                 "moneyline": {"home": {"open": blk("-130"), "close": blk("-125")},
                               "away": {"open": blk("+330"), "close": blk("+340")}},
                 "pointSpread": {"home": {"open": blk("-150", "-0.5"), "close": blk("-155", "-0.5")},
                                 "away": {"open": blk("+120", "+0.5"), "close": blk("+125", "+0.5")}},
                 "total": {"over": {"open": blk("+105", "o2.5"), "close": blk("+110", "o2.5")},
                           "under": {"open": blk("-135", "u2.5"), "close": blk("-140", "u2.5")}}}]
    dump("espn_epl.json", {"events": [
        comp("900101", "2026-12-02T19:30Z", ("CHE", "Chelsea"), ("CRY", "Crystal Palace"), "pre",
             "Wed, December 2nd at 2:30 PM EST", epl_odds, soccer=True)]})

    # box score summary: 12 + 11 invented players, a few DNPs
    labels = ["MIN", "PTS", "FG", "3PT", "FT", "REB", "AST", "TO", "STL", "BLK", "OREB", "DREB", "PF", "+/-"]

    def team_block(code, names, first):
        ath = []
        for i, nm in enumerate(names):
            pid = str(first + i)
            if i >= len(names) - 3:
                ath.append({"athlete": {"id": pid, "displayName": nm}, "starter": False, "didNotPlay": True,
                            "reason": "COACH'S DECISION", "stats": []})
                continue
            mins = 34 - 3 * i
            stats = [str(mins), str(24 - 2 * i), f"{9 - i}-{18 - i}", f"{3 - i % 3}-{7 - i % 3}", "2-2",
                     str(3 + i % 4), str(2 + i % 5), "1", "1", "0", "1", "2", "2", "+3"]
            ath.append({"athlete": {"id": pid, "displayName": nm}, "starter": i < 5, "didNotPlay": False,
                        "reason": "", "stats": stats})
        return {"team": {"abbreviation": code}, "statistics": [{"labels": labels, "athletes": ath}]}

    home_names = ["Pat Example", "Quinn Sample", "Robin Placeholder", "Sidney Mock", "Taylor Dummy", "Uma Fake",
                  "Val Stub", "Wes Demo", "Xan Test", "Yuri Filler", "Zoe Void", "Abe Void"]
    away_names = ["Bo Alpha", "Cy Beta", "Di Gamma", "Ed Delta", "Fay Epsilon", "Gus Zeta", "Hal Eta", "Ivy Theta",
                  "Jo Iota", "Kit Kappa", "Lee Lambda"]
    dump("espn_summary_401910068.json", {
        "header": {"competitions": [{"date": "2026-12-02T00:00Z", "competitors": [
            {"homeAway": "home", "team": {"abbreviation": "CLE"}},
            {"homeAway": "away", "team": {"abbreviation": "IND"}}]}]},
        "boxscore": {"players": [team_block("IND", home_names, 7000), team_block("CLE", away_names, 7100)]}})


# --------------------------------------------------------------------------------------------- injury PDFs
COLS = {"date": 24, "time": 121, "matchup": 201, "team": 265, "player": 426, "status": 587, "reason": 667}


def injury_pdf(path: Path, stamp: str, rows: list) -> None:
    from reportlab.pdfgen import canvas

    w, h = 841.95, 595.35
    c = canvas.Canvas(str(path), pagesize=(w, h), pageCompression=0)
    c.setTitle("Synthetic injury report (test fixture)")

    def text(x, top, s, bold=False, size=10):
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(x, h - top - size * 0.8, s)

    text(288, 46, f"Injury Report: {stamp}", bold=True, size=22)
    for x, s in ((23, "Game Date"), (120, "Game Time"), (200, "Matchup"), (264, "Team"), (425, "Player Name"),
                 (586, "Current Status"), (666, "Reason")):
        text(x, 108, s, bold=True)
    top = 129
    for r in rows:
        # r: dict(date,time,matchup,team,player,status,reason,wrap) ; keys optional
        base = top
        if r.get("wrap"):
            first, second = r["wrap"]
            text(COLS["reason"], base - 7, first)
            base += 0
            text(COLS["reason"], base + 7, second)
        for key in ("date", "time", "matchup", "team", "player", "status"):
            if r.get(key):
                text(COLS[key], base, r[key])
        if r.get("reason"):
            text(COLS["reason"], base, r["reason"])
        top += 22 + (10 if r.get("wrap") else 0)
    text(399, 538, "Page 1 of 1")
    c.showPage()
    c.save()


def injuries() -> None:
    sub = "NOT YET SUBMITTED"

    def rows(carver_status, with_dunn):
        r = [
            dict(date="12/02/2026", time="07:00 (ET)", matchup="DEN@PHI", team="Denver Nuggets",
                 player="Brandt, Casey", status="Questionable", reason="Injury/Illness - Illness"),
            dict(player="Hollis II, Dale", status="Out", reason="G League - On Assignment"),
            dict(player="Ingram, Eli", status="Out", reason="G League - Two-Way"),
            dict(player="Jessup, Troy", status="Out", reason="Injury/Illness - Left Thumb Sprain"),
            dict(team="Philadelphia 76ers", reason=sub),
            dict(matchup="MEM@DET", team="Memphis Grizzlies", reason=sub),
            dict(team="Detroit Pistons", player="Carver, Casey", status=carver_status,
                 wrap=("Injury/Illness - Right Knee", "Tendinopathy")),
        ]
        if with_dunn:
            r.append(dict(player="Dunn, Jordan", status="Out", reason="Injury/Illness - Right Hamstring Strain"))
        r += [
            dict(player="Hartley, Kevin", status="Questionable", reason="Injury/Illness - Left Calf Contusion"),
            dict(player="Isom, Isaac", status="Questionable", reason="G League - Two-Way"),
            dict(player="Okafor, Eben", status="Out", reason="Injury/Illness - Left Oblique Strain"),
            dict(player="Prince, Taylor", status="Out", wrap=("Injury/Illness - Right Knee", "Arthroscopy")),
            dict(player="Reed, Paula", status="Questionable", reason="Injury/Illness - Right Wrist Sprain"),
            dict(time="07:30 (ET)", matchup="CHA@BOS", team="Charlotte Hornets", player="Ajayi, Marcus",
                 status="Out", reason="G League - Two-Way"),
        ]
        return r

    injury_pdf(HERE / "injury_2026-12-02_11_30AM.pdf", "12/02/26 11:30 AM", rows("Questionable", True))
    injury_pdf(HERE / "injury_2026-12-02_11_15AM.pdf", "12/02/26 11:15 AM", rows("Questionable", True))


if __name__ == "__main__":
    pinnacle()
    kalshi()
    polymarket()
    espn()
    injuries()
    print("fixtures written to", HERE)
