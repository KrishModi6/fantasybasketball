"""Player value measures.

Points leagues
  ROS points = FP/G x expected remaining games (schedule x availability x injury)
  VORP       = ROS points - what the same roster spot would bring from the
               waiver wire: the median ROS points of the five best healthy free
               agents. A replacement plays his own games, so the ones a player
               misses count against him. A player who can sit in an IR slot
               leaves his spot free meanwhile, so the bar drops by the share of
               the games left that he's out.

Category leagues
  G-scores (Rosenof 2023): like Z-scores, but the denominator includes the
  week-to-week noise of each category, so volatile categories (steals,
  blocks) are not over-rewarded:  G_c = (x_c - mu_c) / sqrt(sigma_c^2 + tau_c^2 / G)
  with sigma_c the spread of per-game means across rosterable players, tau_c^2
  the per-game variance (of the box-score model the simulator draws from,
  fbb/boxscore.py) and G ~ 3.5 games per week.
  Percentage categories use volume-weighted impact: makes - attempts x league %.
  G-scores compare a player with the average rostered one, so they can't be added up over games: an extra game
  by a below-average player still adds rebounds. What a start is worth (``value_pg``) is measured from zero
  instead, what a team gets from a game nobody plays: the same categories over the same denominators.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from .boxscore import LOADINGS, CategoryScale, week_moments
from .constants import IR_STATUSES

if TYPE_CHECKING:
    from .context import AnalysisContext

GAMES_PER_WEEK = 3.5


class CategoryValuer:
    def __init__(self, ctx: "AnalysisContext"):
        self.cats = ctx.scoring.categories
        self.ctx = ctx
        n_pool = max(50, ctx.s.settings.team_count * 13)
        pool = [p.player_id for p in sorted(ctx.proj.values(), key=lambda p: -(p.fp_pg * p.availability))[:n_pool]]
        lines = np.array([self._line(pid) for pid in pool])
        # What a player adds to each category: its count, or for a percentage his makes less the pool's rate on
        # his attempts. Signed so that more is always better.
        self.impact = CategoryScale(self.cats).impact(lines.sum(axis=0))
        values = lines @ self.impact.T
        one = np.ones(1)
        noise = np.zeros(len(self.cats))
        for pid in pool:
            rates, shock = ctx.events(pid)
            _, cov = week_moments(rates[None], np.array([shock]), one, one, np.zeros(1), 0.0, 0.0)
            noise += np.einsum("ci,ij,cj->c", self.impact, cov, self.impact) / len(pool)
        self.mu = values.mean(axis=0)
        self.denom = np.sqrt(values.var(axis=0) + np.maximum(noise, 0.0) / GAMES_PER_WEEK)
        self.denom[self.denom <= 0] = 1.0  # a category nothing here projects

    def _line(self, pid: str) -> np.ndarray:
        """His projected box score (boxscore.STATS order)."""
        return self.ctx.events(pid)[0] @ LOADINGS

    def gscores(self, pid: str) -> dict[str, float]:
        g = (self.impact @ self._line(pid) - self.mu) / self.denom
        return {c: float(v) for c, v in zip(self.cats, g)}

    def value_pg(self, pid: str) -> float:
        """What one of his starts adds to a team's week, in the G-score's units, against an empty slot. Barely
        above zero for a player who'd cost his team more than he adds."""
        return max(0.01, float((self.impact @ self._line(pid) / self.denom).sum()))


def healthy_free_agents(ctx: "AnalysisContext") -> list[str]:
    """Free agents a team can put to use: not listed out, nor set to miss 3 games or more."""
    return [p.id for p in ctx.s.free_agents() if p.id in ctx.proj and p.injury_status not in IR_STATUSES
            and ctx.proj[p.id].games_out < 3]


def replacement_fp(ctx: "AnalysisContext") -> float:
    top = sorted((ctx.value_pg[p] for p in healthy_free_agents(ctx)), reverse=True)[:5]
    return float(np.median(top)) if top else 0.0


def replacement_ros(ctx: "AnalysisContext") -> float:
    """What a roster spot brings from the waiver wire over the rest of the season: the median of the five best
    healthy free agents by rest-of-season value."""
    top = sorted((ctx.value_pg[p] * ctx.output_games(p) for p in healthy_free_agents(ctx)), reverse=True)[:5]
    return float(np.median(top)) if top else 0.0


def player_values(ctx: "AnalysisContext") -> dict[str, dict]:
    repl = replacement_ros(ctx)
    has_ir = ctx.s.settings.roster_slots.get("IR", 0) > 0
    out = {}
    for pid, pr in ctx.proj.items():
        games = ctx.expected_games(pid)
        output = ctx.output_games(pid)  # his first games of the season count at their opening dip
        v = ctx.value_pg[pid]
        bar = repl
        if has_ir and ctx.s.players[pid].injury_status in IR_STATUSES:
            left = sum(d in ctx.team_days.get(ctx.s.players[pid].pro_team, ()) for d in ctx.days)
            bar *= max(0.0, 1.0 - pr.games_lost / left) if left else 0.0
        out[pid] = {
            "value_pg": v,
            "ros_games": games,
            "ros_value": v * output,
            "vorp": v * output - bar,
        }
    return out
