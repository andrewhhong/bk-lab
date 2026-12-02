"""Historical test of our core rule on soccer: bet a retail book when its price beats the sharp no-vig fair
line by >= threshold. Data: football-data.co.uk (free), which records Pinnacle and several retail books at
the same "pre-closing" snapshot (collected ~Fri/Tue before the round) plus at the close.

Point-in-time: the decision uses ONLY pre-closing prices (fair = devig(Pinnacle pre-close); price = retail
pre-close). The Pinnacle close and the result are used only for grading:
  CLV  = p_close_fair(Pinnacle close, same devig) * d_taken - 1
  P&L  = flat $1 per bet (ROI) and the result
Markets: 1X2 (3-way, Shin) and O/U 2.5 (2-way, power), per docs/research/devig-calibration.md.
Retail books available in the files: Bet365 (B365), William Hill (WH), Bwin (BW), Interwetten (IW), BetVictor (VC).
Caveats: a retail *soccer* book is a proxy for retail; only pre-close/close snapshots exist (no intraday);
limits/voids are not modelled; this is evidence about the method, not about retail NBA.
"""

from __future__ import annotations

import csv
import io
import math
import statistics
from dataclasses import dataclass

from bk_lab.backtest import football_data as fd
from bk_lab.clv import core
from bk_lab.fair import devig

BOOKS = ("B365", "WH", "BW", "IW", "VC")


@dataclass
class Opp:
    league: str
    season: str
    date: str
    match: str
    market: str  # 1x2 | ou25
    outcome: int
    book: str
    d_taken: float
    p_fair: float
    edge: float
    p_close: float
    clv: float
    won: bool


def _f(row: dict, col: str) -> float | None:
    try:
        v = float(row.get(col, "") or "nan")
    except ValueError:
        return None
    return v if math.isfinite(v) and v > 1 else None


def _cols(row: dict, cols: tuple[str, ...]) -> list[float] | None:
    vals = [_f(row, c) for c in cols]
    return None if any(v is None for v in vals) else vals  # type: ignore[return-value]


def opportunities(text: str, league: str, season: str, min_edge: float = 0.0) -> list[Opp]:
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        if not row.get("FTR") or not row.get("HomeTeam"):
            continue
        try:
            hg, ag = int(row["FTHG"]), int(row["FTAG"])
        except (KeyError, ValueError):
            continue
        res = {"H": 0, "D": 1, "A": 2}.get(row["FTR"])
        match = f"{row['HomeTeam']} v {row['AwayTeam']}"
        markets = [
            ("1x2", ("PSH", "PSD", "PSA"), ("PSCH", "PSCD", "PSCA"), ("{b}H", "{b}D", "{b}A"), "shin", res),
            ("ou25", ("P>2.5", "P<2.5"), ("PC>2.5", "PC<2.5"), ("{b}>2.5", "{b}<2.5"), "power",
             0 if hg + ag > 2 else 1),
        ]
        for mkt, pre_cols, close_cols, book_tpl, method, winner in markets:
            pre, close = _cols(row, pre_cols), _cols(row, close_cols)
            if not pre or not close or winner is None:
                continue
            p_pre = devig.devig(pre, method)
            p_close = devig.devig(close, method)
            for b in BOOKS:
                prices = _cols(row, tuple(t.format(b=b) for t in book_tpl))
                if not prices:
                    continue
                for i, d in enumerate(prices):
                    edge = p_pre[i] * d - 1
                    if edge >= min_edge:
                        out.append(Opp(league, season, row.get("Date", ""), match, mkt, i, b, d, p_pre[i], edge,
                                       p_close[i], core.clv(p_close[i], d), i == winner))
    return out


def load(leagues=None, seasons=None, min_edge: float = 0.0, offline: bool = False) -> list[Opp]:
    leagues = leagues or list(fd.LEAGUES)
    seasons = seasons or list(fd.SEASONS)
    opps = []
    for lg in leagues:
        for s in seasons:
            path = fd.cache_path(lg, s)
            if not path.exists():
                if offline:
                    continue
                fd.download(lg, s)
            opps += opportunities(fd._decode(path.read_bytes()), lg, s, min_edge)
    return opps


def summarize(opps: list[Opp]) -> dict:
    if not opps:
        return {"n": 0}
    s = core.summarize([o.clv for o in opps], [o.match + o.date for o in opps])
    pnl = [(o.d_taken - 1) if o.won else -1.0 for o in opps]
    roi = statistics.fmean(pnl)
    roi_t = roi / (statistics.stdev(pnl) / math.sqrt(len(pnl))) if len(pnl) > 1 else None
    return {"n": s.n, "events": s.n_events, "mean_edge_flagged": statistics.fmean(o.edge for o in opps),
            "mean_clv": s.mean, "t_clv_clustered": s.t_clustered, "beat_close": s.beat_rate,
            "roi_flat": roi, "t_roi": roi_t, "mean_odds": statistics.fmean(o.d_taken for o in opps)}
