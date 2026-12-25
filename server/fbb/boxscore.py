"""One player's game as random box-score events: the single model behind every matchup probability.

The matchup simulator (fbb/matchup_sim.py) draws from it, and the quick odds used for whole seasons, rankings and
trades (fbb/strength.py) use its means and covariances, so the two can't disagree about how much a week can swing.

A game is a set of independent Poisson counts (2s and 3s made and missed, free throws made and missed, rebounds,
...), all scaled by one role shock S with mean 1 (minutes and usage move every stat together). The shock's variance
is set per player so the spread of his fantasy points matches his projected game-to-game spread:

    Var(FP) = Var_Poisson + mu^2 Var(S)   =>   Var(S) = (sd^2 - Var_Poisson) / mu^2

A double-double or triple-double happens once a game or not at all, so those two are yes/no draws at the
projected rate, without the shock.
"""

from __future__ import annotations

import numpy as np

from .constants import LOWER_IS_BETTER, RATIO_STATS
from .models import ScoringSettings

EVENTS = ["2PM", "2PX", "3PM", "3PX", "FTM", "FTX", "OREB", "DREB", "AST", "STL", "BLK", "TO", "DD", "TD", "PF"]
_E = {e: i for i, e in enumerate(EVENTS)}
OREB_SHARE = 0.23  # of a player's rebounds, when his own split isn't known: the league's share
ONCE_A_GAME = (_E["DD"], _E["TD"])

# Box-score stats a team's week is totalled in: every counting category and every part of a percentage.
STATS = ["PTS", "REB", "AST", "STL", "BLK", "TO", "3PM", "FGM", "FGA", "FTM", "FTA", "3PA", "DD", "TD",
         "OREB", "DREB", "PF", "FGMI", "FTMI", "3PMI"]
_S = {s: i for i, s in enumerate(STATS)}
SHOCK_VAR_MIN, SHOCK_VAR_MAX = 0.01, 0.8
SHOCK_VAR_DEFAULT = 0.15  # for a player who projects for almost nothing, whose spread says little


def event_rates(per_game: dict[str, float]) -> np.ndarray:
    """Expected count of each event per game played."""
    fga, fgm = per_game.get("FGA", 0.0), per_game.get("FGM", 0.0)
    tpa, tpm = per_game.get("3PA", 0.0), per_game.get("3PM", 0.0)
    fta, ftm = per_game.get("FTA", 0.0), per_game.get("FTM", 0.0)
    two_a = max(fga - tpa, 0.0)
    two_m = min(max(fgm - tpm, 0.0), two_a)
    reb = per_game.get("REB", 0.0)
    oreb = min(per_game.get("OREB", OREB_SHARE * reb), reb)
    r = np.array([
        two_m, two_a - two_m, tpm, max(tpa - tpm, 0.0), ftm, max(fta - ftm, 0.0),
        oreb, reb - oreb, per_game.get("AST", 0.0), per_game.get("STL", 0.0), per_game.get("BLK", 0.0),
        per_game.get("TO", 0.0), min(per_game.get("DD", 0.0), 0.95), min(per_game.get("TD", 0.0), 0.95),
        per_game.get("PF", 0.0),
    ])
    return np.maximum(r, 0.0)


def events_to_stats(ev: np.ndarray) -> dict[str, np.ndarray]:
    """Box-score stats from event counts (last axis = EVENTS)."""
    two_m, two_x = ev[..., _E["2PM"]], ev[..., _E["2PX"]]
    tpm, tpx = ev[..., _E["3PM"]], ev[..., _E["3PX"]]
    ftm, ftx = ev[..., _E["FTM"]], ev[..., _E["FTX"]]
    oreb, dreb = ev[..., _E["OREB"]], ev[..., _E["DREB"]]
    fgm = two_m + tpm
    out = {
        "FGM": fgm, "FGA": fgm + two_x + tpx, "3PM": tpm, "3PA": tpm + tpx, "FTM": ftm, "FTA": ftm + ftx,
        "PTS": 2 * two_m + 3 * tpm + ftm, "REB": oreb + dreb, "OREB": oreb, "DREB": dreb,
        "AST": ev[..., _E["AST"]], "STL": ev[..., _E["STL"]], "BLK": ev[..., _E["BLK"]], "TO": ev[..., _E["TO"]],
        # At most one a game, which the simulator sees to as it draws each game: these may be a week's totals.
        "DD": ev[..., _E["DD"]], "TD": ev[..., _E["TD"]], "PF": ev[..., _E["PF"]],
    }
    out["FGMI"] = out["FGA"] - out["FGM"]
    out["FTMI"] = out["FTA"] - out["FTM"]
    out["3PMI"] = out["3PA"] - out["3PM"]
    out["EFGM"] = out["FGM"] + 0.5 * out["3PM"]
    return out


def fp_weights(scoring: ScoringSettings) -> np.ndarray:
    """Fantasy points contributed by one occurrence of each event."""
    w = np.zeros(len(EVENTS))
    for i in range(len(EVENTS)):
        unit = np.zeros(len(EVENTS))
        unit[i] = 1.0
        w[i] = scoring.fantasy_points({k: float(v) for k, v in events_to_stats(unit).items()})
    return w


def role_shock_var(rates: np.ndarray, fp_sd: float, w_fp: np.ndarray) -> float:
    """Variance of a player's role shock that makes his fantasy points spread by ``fp_sd`` a game."""
    mu = float(rates @ w_fp)
    if mu <= 2.0:
        return SHOCK_VAR_DEFAULT
    var_poisson = float(rates @ (w_fp ** 2))
    return float(np.clip((fp_sd ** 2 - var_poisson) / mu ** 2, SHOCK_VAR_MIN, SHOCK_VAR_MAX))


# Each event's contribution to each stat, so a team's stats are EVENTS counts times this matrix.
LOADINGS = np.zeros((len(EVENTS), len(STATS)))
for _i in range(len(EVENTS)):
    _unit = events_to_stats(np.eye(len(EVENTS))[_i])
    LOADINGS[_i] = [float(_unit[s]) for s in STATS]


# How far a player's shooting in a week strays from his projected percentage, over and above shot-by-shot luck
# (makes, misses -> SD of his true rate). From the projections and box scores of every week 1-19 of 2023-24 to
# 2025-26: twos 0.027, 0.024, 0.018; threes 0.028, 0.033, 0.026; free throws 0.039, 0.038, 0.042.
SHOOTING = (("2PM", "2PX", 0.023), ("3PM", "3PX", 0.029), ("FTM", "FTX", 0.040))


def week_moments(rates: np.ndarray, shock_var: np.ndarray, games: np.ndarray, games_sq: np.ndarray,
                 miss_var: np.ndarray, player_cv: float, team_cv: float) -> tuple[np.ndarray, np.ndarray]:
    """Mean and covariance of a team's box-score totals (STATS order) over a stretch of games.

    One row per player: ``rates`` his events per game, ``shock_var`` his role shock's variance, ``games`` his
    expected games in the lineup each counted at his form that day (sum of q f), ``games_sq`` the same with form
    squared (sum of q f^2) and ``miss_var`` the spread from whether he plays at all (sum of q (1 - q) f^2).
    ``player_cv`` and ``team_cv`` are the week-level swings of fbb/context.py. This is the covariance of exactly
    what the simulator draws, so stats that rise together (points, makes, attempts, turnovers) stay tied.
    """
    shocked = rates.copy()
    shocked[:, ONCE_A_GAME] = 0.0  # a double-double isn't scaled by the shock
    means = rates @ LOADINGS
    scaled = shocked @ LOADINGS
    mean = games @ means
    level = games_sq * shock_var + (player_cv * games) ** 2
    cov = (scaled.T * level) @ scaled + (means.T * miss_var) @ means
    events = games @ rates
    for e in ONCE_A_GAME:  # yes/no, so p (1 - p) rather than p
        events[e] = max(events[e] - float(games_sq @ rates[:, e] ** 2), 0.0)
    cov += (LOADINGS.T * events) @ LOADINGS
    for made, missed, sd in SHOOTING:  # a better or worse shooting week turns misses into makes
        attempts = games * (rates[:, _E[made]] + rates[:, _E[missed]])
        turn = LOADINGS[_E[made]] - LOADINGS[_E[missed]]
        cov += sd ** 2 * float(attempts @ attempts) * np.outer(turn, turn)
    team = games @ scaled
    cov += team_cv ** 2 * np.outer(team, team)
    return mean, cov


class CategoryScale:
    """Turns a team's box-score totals into its categories: each one's value, and how it moves with the totals."""

    def __init__(self, categories: list[str]):
        self.categories = list(categories)
        n = len(self.categories)
        self.sign = np.array([-1.0 if c in LOWER_IS_BETTER else 1.0 for c in self.categories])
        # Whole-number categories can tie, so winning one takes half a unit more than the Normal curve's middle.
        self.step = np.array([0.0 if c in RATIO_STATS else 0.5 for c in self.categories])
        self.modelled = np.array([c in RATIO_STATS or c in _S for c in self.categories], dtype=bool)
        self._num = np.zeros((n, len(STATS)))
        self._den = np.zeros((n, len(STATS)))
        self.ratio = np.zeros(n, dtype=bool)
        for i, c in enumerate(self.categories):
            if c in RATIO_STATS:
                num, den = RATIO_STATS[c]
                self.ratio[i] = True
                self._den[i, _S[den]] = 1.0
                if num == "EFGM":
                    self._num[i, _S["FGM"]], self._num[i, _S["3PM"]] = 1.0, 0.5
                else:
                    self._num[i, _S[num]] = 1.0
            elif c in _S:
                self._num[i, _S[c]] = 1.0

    def impact(self, totals: np.ndarray) -> np.ndarray:
        """What one more of each stat adds to each category at a pool's totals (categories x stats, higher is
        better): itself for a counting stat, and for a percentage his makes less the pool's rate on his attempts."""
        rate = np.where(self.ratio, self.values(totals)[0], 0.0)
        return (self._num - rate[:, None] * self._den) * self.sign[:, None]

    def values(self, totals: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(value of each category, its slope in each stat) at these totals. A percentage with no attempts is 0."""
        made = self._num @ totals
        if not self.ratio.any():
            return made, self._num
        att = self._den @ totals
        safe = np.where(self.ratio & (att > 0), att, 1.0)
        value = np.where(self.ratio, np.where(att > 0, made / safe, 0.0), made)
        slope = np.where(self.ratio[:, None], (self._num - value[:, None] * self._den) / safe[:, None], self._num)
        return value, slope


def stat_vector(stats: dict[str, float]) -> np.ndarray:
    """A source's totals (stat key -> value) in STATS order, missed shots worked out when it leaves them out."""
    s = dict(stats)
    for miss, att, made in (("FGMI", "FGA", "FGM"), ("FTMI", "FTA", "FTM"), ("3PMI", "3PA", "3PM")):
        if miss not in s and att in s:
            s[miss] = s[att] - s.get(made, 0.0)
    return np.array([float(s.get(k, 0.0)) for k in STATS])
