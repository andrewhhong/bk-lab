"""Point-in-time evaluation of the redistribution model on real absences.

For every team game where a regular (>= `min_mpg` minutes, >= `min_played` prior games) was absent, project his
teammates using only box scores BEFORE that date, then compare with what they actually did. The naive baseline is
the teammate's recent average with the absent player (the projection's own baseline, i.e. "ignore the news").
Reported: bias (mean actual - predicted) and MAE, model vs naive, for minutes and points.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from bk_lab.models.redistribution import redistribute
from bk_lab.names import norm_player


@dataclass
class EvalRow:
    team: str
    absent: str
    game_date: str
    player: str
    stat: str
    naive: float
    model: float
    actual: float
    n_without_prior: int


def absences(con, min_mpg: float = 28.0, min_played: int = 5) -> list[tuple[str, str, object, str]]:
    """(team, player, game_date, game_id) for games a regular missed (no row / DNP / 0 min)."""
    regs = con.execute(
        """SELECT team_code, player, min(game_date) FROM player_games WHERE min > 0 GROUP BY 1, 2
           HAVING avg(min) >= ? AND count(*) >= ?""", [min_mpg, min_played]).fetchall()
    out = []
    for team, player, first in regs:
        games = con.execute("""SELECT DISTINCT game_id, game_date FROM player_games WHERE team_code=? AND game_date>?
                               ORDER BY game_date""", [team, first]).fetchall()
        played = {r[0] for r in con.execute(
            "SELECT game_id FROM player_games WHERE team_code=? AND player=? AND min>0 AND NOT dnp",
            [team, player]).fetchall()}
        out += [(team, player, gd, gid) for gid, gd in games if gid not in played]
    return out


def evaluate(con, min_mpg: float = 28.0, min_played: int = 5) -> list[EvalRow]:
    rows = []
    for team, absent, gd, gid in absences(con, min_mpg, min_played):
        actual = {norm_player(r[0]): r[1:] for r in con.execute(
            "SELECT player, min, pts FROM player_games WHERE game_id=? AND team_code=? AND min>0 AND NOT dnp",
            [gid, team]).fetchall()}
        for p in redistribute(con, team, absent, gd, "out"):
            a = actual.get(norm_player(p.player))
            if a is None:
                continue  # teammate didn't play: a prop would be void
            for stat, val in (("min", a[0]), ("pts", a[1])):
                rows.append(EvalRow(team, absent, str(gd), p.player, stat, p.baseline[stat], p.projection[stat],
                                    val, p.n_without))
    return rows


def summarize(rows: list[EvalRow], stat: str, min_abs_delta: float = 0.0) -> dict:
    rs = [r for r in rows if r.stat == stat and abs(r.model - r.naive) >= min_abs_delta]
    if len(rs) < 2:
        return {"n": len(rs)}
    err_m = [r.actual - r.model for r in rs]
    err_n = [r.actual - r.naive for r in rs]
    diff = [abs(n) - abs(m) for m, n in zip(err_m, err_n, strict=True)]  # >0: model better
    sd = statistics.stdev(diff)
    by_game: dict[tuple, list[float]] = {}
    for r, d in zip(rs, diff, strict=True):
        by_game.setdefault((r.team, r.game_date, r.absent), []).append(d)
    gm = [statistics.fmean(v) for v in by_game.values()]
    t_cl = statistics.fmean(gm) / (statistics.stdev(gm) / len(gm) ** 0.5) if len(gm) > 1 and statistics.stdev(gm) else None
    return {"t_gain_clustered": t_cl,"n": len(rs), "games": len({(r.team, r.game_date, r.absent) for r in rs}),
            "bias_naive": statistics.fmean(err_n), "bias_model": statistics.fmean(err_m),
            "mae_naive": statistics.fmean(abs(e) for e in err_n), "mae_model": statistics.fmean(abs(e) for e in err_m),
            "mae_gain": statistics.fmean(diff), "t_gain": statistics.fmean(diff) / (sd / len(diff) ** 0.5) if sd else None}
