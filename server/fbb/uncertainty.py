"""How sure a projected rest-of-season change is, and the words the app uses for it.

A trade swaps some players' production for others', so what can go wrong is how those players turn out. For a
side's projected change D the real one is taken as Normal around D with

    Var = LEVEL_VAR x sum of P^2  +  GAME_VAR x sum of S x sd^2

over the players who join or leave the roster: P what each is projected to add to the lineup the rest of the way,
S the starts behind it and sd his game-to-game spread. The first term is how far a player's level and health can
end up from the projection, the second the luck of single games. Both weights are fitted on what trades really
did in past seasons and checked on a season left out of the fit (scripts/backtest_trades.py).
"""

from __future__ import annotations

import math
from collections.abc import Iterable

LEVEL_VAR = 0.11
GAME_VAR = 1.0

# The chance a trade helps that each label needs, mirrored for losses. Below the first the trade is a toss-up.
SLIGHT, MODERATE, STRONG = 0.60, 0.70, 0.85
GRADES = ("strong win", "moderate win", "slight advantage", "fair", "slight disadvantage", "moderate loss", "strong loss")
Z80 = 1.2816  # an 80% range is this many standard deviations either side


def normal_cdf(z: float) -> float:
    """Standard normal CDF. erfc keeps precision in the tails."""
    return 0.5 * math.erfc(-z / math.sqrt(2.0))


def change_sd(moved: Iterable[tuple[float, float, float]]) -> float:
    """Standard deviation of a rest-of-season change, from (projected output, starts, game-to-game sd) for each
    player who joins or leaves."""
    level = games = 0.0
    for output, starts, sd in moved:
        level += output ** 2
        games += starts * sd ** 2
    return math.sqrt(LEVEL_VAR * level + GAME_VAR * games)


def chance_of_gain(delta: float, sd: float) -> float:
    """Chance the real change is a gain. With nothing uncertain left, the projection is the answer."""
    if sd <= 1e-9:
        return 0.5 if abs(delta) <= 1e-9 else float(delta > 0)
    return normal_cdf(delta / sd)


def grade(p_gain: float, material: bool) -> str:
    """The label for a side of a trade. ``material``: whether the change is big enough to matter at all, so a
    tiny gain that's nearly certain is still a fair trade."""
    p = max(p_gain, 1.0 - p_gain)
    if not material or p < SLIGHT:
        return "fair"
    better = p_gain > 0.5
    if p < MODERATE:
        return "slight advantage" if better else "slight disadvantage"
    if p < STRONG:
        return "moderate win" if better else "moderate loss"
    return "strong win" if better else "strong loss"


def verdict_of(label: str) -> str:
    """The three-way verdict (advantageous, neutral, disadvantageous) of a grade."""
    i = GRADES.index(label)
    return "advantageous" if i < 3 else "neutral" if i == 3 else "disadvantageous"
