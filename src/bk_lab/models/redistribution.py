"""Minutes/usage redistribution when a player is ruled out (or returns). ESTIMATES.

For team T and absent player X, using this season's box scores (player_games) up to `as_of`:
  window   = T's games from X's first appearance for T onward (so trades/rookies don't count as "X out")
  X out    = a team game in the window where X has no row, DNP, or 0 minutes
  For each teammate Y (who appeared in >= 3 of T's last 10 games), conditioning on Y playing:
    with_s    = mean of stat s in games X played;  without_s = mean in games X was out (n_wo games)
    raw_s     = without_s - with_s
    prior_s   = eff_s * X_avg_s * share_Y_s       share = Y's with_s / sum of teammates' with_s
                (minutes: eff = 1.0, a fixed 240-min pie; counting stats: eff = 0.75, assumption: not all
                 of X's production is replaced; labelled as such)
    delta_s   = (n_wo * raw_s + K * prior_s) / (n_wo + K)          K = 5 (shrinkage toward the prior)
  baseline  = Y's mean over his last 10 games WITH X (X newly out) or WITHOUT X (X returning)
  projection = baseline + delta (out) or baseline - delta (return); sd = Y's own game-to-game sd (floored)
P(over line) uses a normal approximation: crude, labelled an estimate, meant to rank alerts, not to price bets.
"""

from __future__ import annotations

import datetime as dt
import math
import statistics
from dataclasses import dataclass, field

from bk_lab.names import norm_player

STATS = ("min", "pts", "reb", "ast", "fg3m")
EFF = {"min": 1.0, "pts": 0.75, "reb": 0.75, "ast": 0.75, "fg3m": 0.75}
SD_FLOOR = {"min": 3.0, "pts": 3.0, "reb": 1.5, "ast": 1.2, "fg3m": 0.8, "pra": 4.0}
K = 5.0


@dataclass
class Projection:
    team: str
    absent: str
    direction: str  # "out" | "return"
    player: str
    n_with: int
    n_without: int
    baseline: dict[str, float]
    delta: dict[str, float]
    raw_delta: dict[str, float | None]
    prior_delta: dict[str, float]
    projection: dict[str, float]
    sd: dict[str, float]
    notes: list[str] = field(default_factory=list)
    label: str = "estimate"

    def p_over(self, stat: str, line: float) -> float:
        mu, sd = self.projection[stat], self.sd[stat]
        return 0.5 * math.erfc((line - mu) / (sd * math.sqrt(2)))


def _mean(xs):
    return statistics.fmean(xs) if xs else None


def redistribute(con, team: str, absent: str, as_of: dt.date, direction: str = "out",
                 min_games: int = 3) -> list[Projection]:
    rows = con.execute(
        """SELECT game_id, game_date, player, min, pts, reb, ast, fg3m, dnp FROM player_games
           WHERE team_code = ? AND game_date < ? ORDER BY game_date""", [team, as_of]).fetchall()
    if not rows:
        return []
    games: dict[str, dt.date] = {}
    by_game: dict[str, dict[str, dict]] = {}
    for gid, gd, pl, mn, pts, reb, ast, fg3, dnp in rows:
        games[gid] = gd
        rec = {"min": mn, "pts": pts, "reb": reb, "ast": ast, "fg3m": fg3, "played": (not dnp) and mn > 0}
        by_game.setdefault(gid, {})[norm_player(pl)] = rec | {"name": pl}
    order = sorted(games, key=games.get)
    xk = norm_player(absent)
    x_games = [g for g in order if xk in by_game[g]]
    if not x_games:
        return []  # X never appeared for this team this season
    window = [g for g in order if games[g] >= games[x_games[0]]]
    x_played = [g for g in window if by_game[g].get(xk, {}).get("played")]
    x_out = [g for g in window if not by_game[g].get(xk, {}).get("played")]
    x_avg = {s: _mean([by_game[g][xk][s] for g in x_played]) or 0.0 for s in STATS}
    recent = order[-10:]
    mates = {k for g in recent for k, r in by_game[g].items() if k != xk and r["played"]}
    mates = {k for k in mates if sum(1 for g in recent if by_game[g].get(k, {}).get("played")) >= min_games}

    def vals(k, gs, s):
        return [by_game[g][k][s] for g in gs if by_game[g].get(k, {}).get("played")]

    with_means = {k: {s: _mean(vals(k, x_played, s)) or 0.0 for s in STATS} for k in mates}
    totals = {s: sum(w[s] for w in with_means.values()) or 1.0 for s in STATS}
    out = []
    for k in sorted(mates):
        name = next(by_game[g][k]["name"] for g in reversed(order) if k in by_game[g])
        n_w, n_wo = len(vals(k, x_played, "min")), len(vals(k, x_out, "min"))
        raw, prior, delta, base, sd = {}, {}, {}, {}, {}
        for s in STATS:
            wm = _mean(vals(k, x_played, s))
            wom = _mean(vals(k, x_out, s))
            raw[s] = (wom - wm) if (wm is not None and wom is not None) else None
            prior[s] = EFF[s] * x_avg[s] * (with_means[k][s] / totals[s])
            delta[s] = ((n_wo * raw[s] + K * prior[s]) / (n_wo + K)) if raw[s] is not None else prior[s]
            base_games = x_played if direction == "out" else x_out
            bvals = vals(k, base_games, s)[-10:]
            base[s] = _mean(bvals) if bvals else (with_means[k][s] if direction == "out" else 0.0)
            all_vals = vals(k, window, s)
            sd[s] = max(statistics.stdev(all_vals), SD_FLOOR[s]) if len(all_vals) >= 3 else SD_FLOOR[s] * 2
        sign = 1 if direction == "out" else -1
        proj = {s: max(0.0, base[s] + sign * delta[s]) for s in STATS}
        for d in (base, delta, proj):
            d["pra"] = d["pts"] + d["reb"] + d["ast"]
        sd["pra"] = max(math.sqrt(sd["pts"] ** 2 + sd["reb"] ** 2 + sd["ast"] ** 2), SD_FLOOR["pra"])
        notes = []
        if direction == "return" and not x_out:
            notes.append("no games without the returning player in window")
        if n_wo < 3:
            notes.append(f"only {n_wo} games without {absent}: mostly prior")
        out.append(Projection(team, absent, direction, name, n_w, n_wo, base, delta, raw, prior, proj, sd, notes))
    out.sort(key=lambda p: -abs(p.delta["pts"]))
    return out
