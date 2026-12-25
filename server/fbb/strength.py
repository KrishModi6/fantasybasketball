"""Team strength: weekly score distributions, matchup odds, season simulation.

Points leagues: a team's weekly score is approximately Normal with the mean and
variance accumulated from every expected start in ``AnalysisContext.project_window``
(sum of many independent player-games -> CLT), so
    P(A beats B) = Phi((mu_A - mu_B) / sqrt(var_A + var_B)).

Category leagues: a team's box-score totals for the week are jointly Normal with
the mean and covariance of fbb/boxscore.py (percentages via the delta method). The
categories are decided together, on draws from that joint distribution, because they
aren't independent: a week with more games lifts points, rebounds and turnovers at
once. Whole-number categories can tie.

The headline "power score" is an all-play win rate (each team vs. every other
team, every week), which removes schedule luck: mostly the expected one over the
next three weeks, partly the real one over the weeks played. Beside it is the same
score over the rest of the regular season. Playoff and title odds come from a Monte Carlo of the actual remaining schedule
and the bracket.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from itertools import combinations

import numpy as np

from .boxscore import STATS, CategoryScale, stat_vector
from .constants import RATIO_STATS
from .context import AnalysisContext, WindowResult
from .rosters import season_roster, season_windows
from .uncertainty import normal_cdf


_erfc = np.frompyfunc(math.erfc, 1, 1)


def normal_cdf_all(z: np.ndarray) -> np.ndarray:
    """normal_cdf of every element."""
    return 0.5 * _erfc(-z / math.sqrt(2.0)).astype(float)


N_SIMS = 5000
# Draws used to decide a category matchup, the same ones for every matchup (and their mirror images), so two
# rosters are compared on equal luck. The sampling error of a win chance is under a point.
CATEGORY_DRAWS = 4000
WINNERS_BRACKET = "WINNERS_BRACKET"  # ESPN's playoffTierType for a championship-bracket game
# How far a team's projected level can be off for the whole rest of the season (injuries, trades and form that the
# weekly spread treats as independent). Each simulated season draws one level per team. Without it playoff odds were
# far too sure (calibration slope 0.49); at 0.10 the slope is 0.93 and the Brier score 9% lower
# (scripts/backtest_sims.py). Draft-day odds are still a little too sure.
SEASON_TEAM_CV = 0.10
# Both power scores count the weeks played for this much of the share of the regular season they make up (so by
# the last week they're half of it) and the projection for the rest. Until 7.2.1 it was the head-to-head record
# at the full share, over the rest of the season. In 900 synthetic leagues on 2023-24 to 2025-26 box scores, the
# pairs of teams put in the right order for the next three weeks: that 64.5%, all-play at half the share over the
# rest of the season 66.8%, and over the next three weeks 68.8% (docs/METHODOLOGY.md, section 3).
SEASON_WEIGHT = 0.5
NEAR_WEEKS = 3  # the power score that ranks teams looks this many weeks ahead, the current one included
FORM_WEEKS = 3  # recent form: the last this many weeks played
RANKING_METHOD = 1  # raise it whenever the ranking formula changes: saved ranks are only compared within one method
CATEGORY_EDGE = 0.08  # a category this far from even against the rest of the league is a strength or a weakness


@dataclass
class TeamStrength:
    team_id: int
    name: str
    abbrev: str
    owner: str | None
    rank: int = 0  # by power_score: how good the team is right now
    power_score: float = 0.0  # season_weight * season_pct + (1 - season_weight) * near_allplay
    near_allplay: float = 0.0  # expected all-play win rate over the next NEAR_WEEKS weeks
    near_weeks: int = NEAR_WEEKS  # how many weeks that is (fewer at the end of the season)
    ros_rank: int = 0  # by ros_score
    ros_score: float = 0.0  # the same blend with projected_allplay: the rest of the season
    projected_allplay: float = 0.0  # expected all-play win rate over the remaining regular-season weeks
    season_pct: float | None = None  # win rate in the weeks played, ties as half (None before any)
    season_basis: str | None = None  # what season_pct is: "all_play", or "record" without weekly scores
    season_weight: float = 0.0  # how much of both scores season_pct is
    recent_form: float | None = None  # all-play win rate in the last FORM_WEEKS weeks played; not in the ranking
    form_weeks: int = 0  # how many weeks that is
    ppw: float = 0.0
    ppw_vs_avg: float = 0.0
    luck_ppw: float | None = None  # pts/week its players ran above (+) or below (-) their xFP; None without tracking
    wins: int = 0
    losses: int = 0
    ties: int = 0
    proj_wins: float = 0.0  # expected final wins
    proj_losses: float = 0.0  # proj_wins + proj_losses + proj_ties == proj_games
    proj_ties: int = 0  # ties so far (the simulation plays the rest to a result)
    proj_games: int = 0  # regular-season games: fewer than the weeks when the team has byes
    byes: int = 0  # regular-season weeks without a game (an odd number of teams leaves one out each week)
    playoff_odds: float = 0.0
    title_odds: float = 0.0
    avg_seed: float = 0.0
    current: dict | None = None
    explanation: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)

    def proj_record(self) -> tuple[int, int, int]:
        """The projected record in whole games: expected wins rounded, the rest losses (and the ties so far),
        so it adds up to the team's games. Rounding wins and losses each on their own could make it a game
        more."""
        w = math.floor(self.proj_wins + 0.5)
        return w, self.proj_games - self.proj_ties - w, self.proj_ties


class MatchupModel:
    """Win probabilities from per-team, per-matchup-period window results."""

    def __init__(self, ctx: AnalysisContext, results: dict[int, WindowResult]):
        self.ctx = ctx
        self.results = results
        # Points or category stats already scored in the current matchup, and in an earlier one still undecided.
        self.partial: dict[tuple[int, int], float] = {}
        self.partial_stats: dict[tuple[int, int], dict[str, float]] = {}
        self.scale = None if ctx.is_points else CategoryScale(ctx.scoring.categories)
        self._weeks: dict[tuple[int, int], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
        self.decided: dict[tuple[int, int, int], float] = {}  # (team, opponent, week) -> 1 won, 0 lost, 0.5 tied
        cur = ctx.s.current_matchup_period
        for m in ctx.s.matchups:
            if m.winner != "UNDECIDED" and m.away_team_id is not None:
                home = {"HOME": 1.0, "AWAY": 0.0}.get(m.winner, 0.5)
                self.decided[(m.home_team_id, m.away_team_id, m.matchup_period)] = home
                self.decided[(m.away_team_id, m.home_team_id, m.matchup_period)] = 1.0 - home
            # The current one counts even once it's decided: after the season ESPN may leave the last matchup current.
            if m.matchup_period <= cur and (m.winner == "UNDECIDED" or m.matchup_period == cur):
                if ctx.is_points:
                    self.partial[(m.home_team_id, m.matchup_period)] = m.home_score
                    if m.away_team_id is not None:
                        self.partial[(m.away_team_id, m.matchup_period)] = m.away_score
                self.partial_stats[(m.home_team_id, m.matchup_period)] = dict(m.home_stats)
                if m.away_team_id is not None:
                    self.partial_stats[(m.away_team_id, m.matchup_period)] = dict(m.away_stats)

    def parts(self, team_id: int, mp: int, window: WindowResult | None = None) -> tuple[float, float, float]:
        """A week's score in two parts, and its variance: the points still to come (projected) and the points
        already scored (fixed). Only the first can still turn out differently. ``window`` is a roster the team might
        have instead."""
        m, v = (window or self.results[team_id]).by_mp.get(mp, [0.0, 0.0])
        return m, self.partial.get((team_id, mp), 0.0), v

    def dist(self, team_id: int, mp: int, window: WindowResult | None = None) -> tuple[float, float]:
        """A week's projected score and its variance, judged on its own (with the season's end less certain)."""
        m, scored, v = self.parts(team_id, mp, window)
        return m + scored, v + (self.ctx.late_week_cv(mp) * m) ** 2

    # -- category leagues ------------------------------------------------------
    def category_week(self, team_id: int, mp: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """A team's week in each category: the projected final value (what's counted so far included), how much
        of it moves with the team's level (nothing already counted does), and the covariance between categories."""
        key = (team_id, mp)
        if key not in self._weeks:
            self._weeks[key] = self.roster_week(team_id, mp, self.results[team_id])
        return self._weeks[key]

    def roster_week(self, team_id: int, mp: int, window: WindowResult) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """category_week for a roster the team might have instead (a window projected with other players)."""
        scored = stat_vector(self.partial_stats.get((team_id, mp), {}))
        mean, cov = window.moments.get(mp) or (np.zeros(len(STATS)), np.zeros((len(STATS), len(STATS))))
        value, slope = self.scale.values(mean + scored)
        return value, slope @ mean, slope @ cov @ slope.T

    def _category_gap(self, a: int, b: int, mp: int, alone: bool = True) -> tuple[np.ndarray, np.ndarray]:
        """Mean and covariance of a's lead over b in each category, signed so that ahead is positive. ``alone``:
        the week is judged on its own, not inside a simulated season that already draws each team's level."""
        va, sa, ca = self.category_week(a, mp)
        vb, sb, cb = self.category_week(b, mp)
        late = self.ctx.late_week_cv(mp) if alone else 0.0
        if late:
            ca, cb = ca + late ** 2 * np.outer(sa, sa), cb + late ** 2 * np.outer(sb, sb)
        sign = self.scale.sign
        gap, cov = sign * (va - vb), (ca + cb) * np.outer(sign, sign)
        unknown = ~self.scale.modelled  # a category the box-score model doesn't cover is a coin flip, not a tie
        gap[unknown], cov[unknown, :], cov[:, unknown] = 0.0, 0.0, 0.0
        cov[unknown, unknown] = 1.0
        return gap, cov

    def _step(self) -> np.ndarray:
        return np.where(self.scale.modelled, self.scale.step, 0.0)

    def category_margin(self, a: int, b: int, mp: int, noise: np.ndarray, level_a=None, level_b=None) -> np.ndarray:
        """Categories won by a minus those won by b, for each row of ``noise`` (standard Normal, one column a
        category). ``level_a`` and ``level_b`` scale what each team has still to produce, a row at a time."""
        gap, cov = self._category_gap(a, b, mp, alone=level_a is None)
        w, vec = np.linalg.eigh(cov)
        lead = gap + noise @ (vec * np.sqrt(np.maximum(w, 0.0))).T
        for tid, level, side in ((a, level_a, 1.0), (b, level_b, -1.0)):
            if level is not None:
                lead = lead + np.outer(level - 1.0, side * self.scale.sign * self.category_week(tid, mp)[1])
        step = self._step()
        return (lead > step + 1e-12).sum(axis=1) - (lead < -step - 1e-12).sum(axis=1)

    def p_win(self, a: int, b: int, mp: int) -> float:
        """Chance a beats b in a week, a tie as half."""
        if self.ctx.is_points:
            ma, va = self.dist(a, mp)
            mb, vb = self.dist(b, mp)
            return normal_cdf((ma - mb) / math.sqrt(max(va + vb, 1.0)))
        margin = self.category_margin(a, b, mp, _draws(len(self.scale.categories)))
        return float((margin > 0).mean() + 0.5 * (margin == 0).mean())

    def matchup_odds(self, a: int, b: int, mp: int) -> float:
        """Chance a wins its matchup with b. The league's own result once there is one: a level final goes to a
        tiebreak the scores don't show."""
        result = self.decided.get((a, b, mp))
        return self.p_win(a, b, mp) if result is None else result

    def categories_won(self, a: int, b: int, mp: int) -> tuple[float, float]:
        """How many categories each team should win in a week. One that ends level counts for neither."""
        gap, cov = self._category_gap(a, b, mp)
        sd = np.sqrt(np.maximum(np.diag(cov), 1e-12))
        ours, theirs = (float(normal_cdf_all((lead - self._step()) / sd).sum()) for lead in (gap, -gap))
        return ours, theirs


@lru_cache(maxsize=8)
def _draws(n: int) -> np.ndarray:
    half = np.random.default_rng(20261).standard_normal((CATEGORY_DRAWS // 2, n))
    return np.vstack([half, -half])


def weeks_left(ctx: AnalysisContext) -> float:
    """How many weeks of games are left, to turn what a team has to come into a rate per week. The last days of the
    season's last matchup are measured by their share of its NBA games: counted as a whole week, a team's points per
    week fell a little every day of the final."""
    mps = ctx.remaining_mps()
    if len(mps) != 1:
        return max(1.0, len(ctx.days) / 7)
    days, left = ctx.matchup_days(mps[0], from_today=False), ctx.matchup_days(mps[0])
    games = ctx.s.schedule.games
    total = sum(len(games.get(d, ())) for d in days)
    share = sum(len(games.get(d, ())) for d in left) / total if total else 0.0
    return max(share, len(left) / len(days)) * max(1.0, len(days) / 7)


def team_windows(ctx: AnalysisContext, rosters: dict[int, list[str]] | None = None) -> dict[int, WindowResult]:
    out = {}
    for t in ctx.s.teams:
        roster = rosters[t.id] if rosters and t.id in rosters else ctx.team_roster(t.id)
        out[t.id] = ctx.project_window(roster, team_id=t.id)
    return out


class AllPlay:
    """A roster against every other team in the league, in each week left: the yardstick for what a change to a
    roster is worth. It doesn't depend on who a team happens to play, and it's in the terms a league is won in."""

    def __init__(self, ctx: AnalysisContext, windows: dict[int, WindowResult]):
        self.ctx = ctx
        self.mm = MatchupModel(ctx, windows)
        self.mps = ctx.remaining_mps()
        self.ids = [t.id for t in ctx.s.teams]
        if ctx.is_points:
            weeks = [[self.mm.dist(t, mp) for mp in self.mps] for t in self.ids]
            self.value = np.array([[m for m, _ in w] for w in weeks]).reshape(len(self.ids), len(self.mps))
            self.var = np.array([[v for _, v in w] for w in weeks]).reshape(len(self.ids), len(self.mps))
        else:
            weeks = [[self.mm.category_week(t, mp) for mp in self.mps] for t in self.ids]
            shape = (len(self.ids), len(self.mps), len(self.mm.scale.categories))
            self.value = np.array([[v for v, _, _ in w] for w in weeks]).reshape(shape)
            self.var = np.array([[np.diag(c) for _, _, c in w] for w in weeks]).reshape(shape)

    def _others(self, team_id: int) -> np.ndarray:
        return np.array([t != team_id for t in self.ids])

    def categories(self, team_id: int, window: WindowResult) -> np.ndarray:
        """Share of the league's other teams this roster beats in each category (columns), a tie as half, in each
        week left (rows). A row added up is the categories it wins that week."""
        scale = self.mm.scale
        if not self.mps or len(self.ids) < 2:
            return np.zeros((len(self.mps), len(scale.categories)))
        own = [self.mm.roster_week(team_id, mp, window) for mp in self.mps]
        others = self._others(team_id)
        gap = scale.sign * (np.array([v for v, _, _ in own]) - self.value[others])
        sd = np.sqrt(np.maximum(np.array([np.diag(c) for _, _, c in own]) + self.var[others], 1e-12))
        share = 0.5 * (1.0 + normal_cdf_all((gap - scale.step) / sd) - normal_cdf_all((-gap - scale.step) / sd))
        return np.where(scale.modelled, share.mean(axis=0), 0.5)

    def output(self, team_id: int, window: WindowResult) -> float:
        """What a roster produces the rest of the season: fantasy points, or categories won in a category league."""
        return window.mean if self.ctx.is_points else float(self.categories(team_id, window).sum())

    def per_value(self) -> float:
        """Categories a week that one unit of player value (CategoryValuer.value_pg x starts) adds, on average over
        the league's teams, weeks and categories: the slope of ``categories`` near where teams really are."""
        scale, valuer = self.mm.scale, self.ctx.cat_valuer
        if not self.mps or len(self.ids) < 2 or valuer is None:
            return 0.0
        attempts = {}  # a percentage moves by makes above average over the attempts taken
        for i, c in enumerate(scale.categories):
            if scale.ratio[i]:
                den = STATS.index(RATIO_STATS[c][1])
                n = [self.mm.results[t].moments[mp][0][den] for t in self.ids for mp in self.mps if mp in self.mm.results[t].moments]
                attempts[i] = max(float(np.mean(n)) if n else 1.0, 1.0)
        slopes = []
        a, b = np.nonzero(~np.eye(len(self.ids), dtype=bool))
        for i in np.nonzero(scale.modelled)[0]:
            gap, var = self.value[a, :, i] - self.value[b, :, i], self.var[a, :, i] + self.var[b, :, i]
            open_ = var > 1e-9  # a week with nothing left to play can't be changed
            if open_.any():
                density = np.exp(-0.5 * gap[open_] ** 2 / var[open_]) / np.sqrt(2 * math.pi * var[open_])
                slopes.append(float(density.mean()) * valuer.denom[i] / attempts.get(i, 1.0))
        return float(np.mean(slopes)) if slopes else 0.0

    def win_chance(self, team_id: int, window: WindowResult) -> float:
        """Chance this roster wins an average week against an average team in the league."""
        if not self.mps or len(self.ids) < 2:
            return 0.5
        if self.ctx.is_points:
            own = np.array([self.mm.dist(team_id, mp, window) for mp in self.mps])
            others = self._others(team_id)
            sd = np.sqrt(np.maximum(own[:, 1] + self.var[others], 1.0))
            return float(normal_cdf_all((own[:, 0] - self.value[others]) / sd).mean())
        mm = MatchupModel(self.ctx, {**self.mm.results, team_id: window})
        mm._weeks = {k: v for k, v in self.mm._weeks.items() if k[0] != team_id}
        return float(np.mean([mm.p_win(team_id, o, mp) for o in self.ids if o != team_id for mp in self.mps]))


def remaining_schedule(ctx: AnalysisContext) -> list[tuple[int, int, int]]:
    """(mp, home, away) for the regular-season matchups not in the teams' records; round-robin if unknown.

    That's every undecided matchup from the current week on, and a week that's over with no result yet
    (ESPN between a week's end and its results; a demo league, which never has any). A file import's
    records can already count those weeks, so a past one is added only while both teams' records and
    games left fall short of their schedule.
    """
    reg = ctx.s.settings.regular_season_matchups
    cur = ctx.s.current_matchup_period
    scheduled = [m for m in ctx.s.matchups if m.away_team_id is not None and m.matchup_period <= reg]
    if scheduled:
        games = [(m.matchup_period, m.home_team_id, m.away_team_id) for m in scheduled
                 if m.matchup_period >= cur and m.winner == "UNDECIDED"]
        per_week = ctx.scoring.results_per_week
        short = {t.id: -((t.wins + t.losses + t.ties) // per_week) for t in ctx.s.teams}
        for m in scheduled:
            short[m.home_team_id] = short.get(m.home_team_id, 0) + 1
            short[m.away_team_id] = short.get(m.away_team_id, 0) + 1
        for _, a, b in games:
            short[a] -= 1
            short[b] -= 1
        past = [m for m in scheduled if m.matchup_period < cur and m.winner == "UNDECIDED"]
        for m in sorted(past, key=lambda m: -m.matchup_period):  # the latest week is the one still to post
            if short[m.home_team_id] > 0 and short[m.away_team_id] > 0:
                games.append((m.matchup_period, m.home_team_id, m.away_team_id))
                short[m.home_team_id] -= 1
                short[m.away_team_id] -= 1
        return games
    ids = [t.id for t in ctx.s.teams]
    rr = round_robin(ids)
    out = []
    for mp in range(cur, reg + 1):
        for a, b in rr[(mp - 1) % len(rr)]:
            out.append((mp, a, b))
    return out


def _head_to_head(ctx: AnalysisContext, col: dict[int, int]) -> np.ndarray | None:
    """Regular-season results so far as wins of each team (row) over each other one, a tie as half. None when the
    league doesn't list its results, or counts every category as a game."""
    s = ctx.s
    done = [m for m in s.matchups if m.winner != "UNDECIDED" and m.away_team_id is not None
            and m.matchup_period <= s.settings.regular_season_matchups]
    if ctx.scoring.each_category or (not done and any(t.wins + t.losses for t in s.teams)):
        return None
    beat = np.zeros((len(col), len(col)))
    for m in done:
        a, b = col.get(m.home_team_id), col.get(m.away_team_id)
        if a is None or b is None:
            continue
        home = {"HOME": 1.0, "AWAY": 0.0}.get(m.winner, 0.5)
        beat[a, b] += home
        beat[b, a] += 1.0 - home
    return beat


def round_robin(ids: list[int]) -> list[list[tuple[int, int]]]:
    teams = list(ids)
    if len(teams) % 2:
        teams.append(-1)
    n = len(teams)
    rounds = []
    for r in range(n - 1):
        pairs = []
        for i in range(n // 2):
            a, b = teams[i], teams[n - 1 - i]
            if a != -1 and b != -1:
                pairs.append((a, b) if r % 2 == 0 else (b, a))
        rounds.append(pairs)
        teams = [teams[0]] + [teams[-1]] + teams[1:-1]
    return rounds


def simulate_season(ctx: AnalysisContext, mm: MatchupModel, n: int = N_SIMS, seed: int = 11) -> dict[int, dict]:
    rng = np.random.default_rng(seed)
    ids = [t.id for t in ctx.s.teams]
    col = {tid: i for i, tid in enumerate(ids)}
    T = len(ids)
    # In an each-category league every category is its own win, loss or tie in the standings.
    per_week = ctx.scoring.results_per_week
    won = np.zeros((n, T))  # wins in the games simulated, a tie as half
    beat = _head_to_head(ctx, col)  # wins of each team over each other one, this season
    beat = np.tile(beat, (n, 1, 1)) if beat is not None else None
    left = {tid: 0 for tid in ids}
    level = 1 + SEASON_TEAM_CV * rng.standard_normal((n, T))
    for mp, a, b in remaining_schedule(ctx):
        ca, cb = col[a], col[b]
        if per_week > 1:
            noise = rng.standard_normal((n, len(ctx.scoring.categories)))  # one Courtside doesn't know: half a win each
            share = 0.5 * (per_week + mm.category_margin(a, b, mp, noise, level[:, ca], level[:, cb]))
        else:
            share = _wins(mm, a, b, mp, level[:, ca], level[:, cb], rng).astype(float)
        won[:, ca] += share
        won[:, cb] += per_week - share
        if beat is not None:
            beat[:, ca, cb] += share
            beat[:, cb, ca] += per_week - share
        left[a] += per_week
        left[b] += per_week
    wins = won + np.array([t.wins + 0.5 * t.ties for t in ctx.s.teams])  # standings: a tie is half a win
    # Standings go by win percentage: with an odd number of teams some play a game fewer (a bye), and
    # counting wins gave each extra game about 8 points of playoff odds. With equal games it's the same order.
    games = np.array([t.wins + t.losses + t.ties + left[t.id] for t in ctx.s.teams], dtype=float)
    pct = wins / np.maximum(games, 1.0)

    # Seeding: win percentage, then the league's tiebreak. ESPN's default is the record among the tied teams, then
    # total points, which here is what's been scored so far plus what's projected. Each step stays below the
    # smallest gap the one before it can leave, so it only orders exact ties.
    total = np.array([mm.results[tid].mean for tid in ids])
    if ctx.is_points:
        total = total + np.array([t.points_for for t in ctx.s.teams])
    points = (total - total.min()) / (np.ptp(total) or 1.0)
    points = points * 0.99 + rng.random((n, T)) * 0.01  # level on points too: either way
    among = np.zeros((n, T))
    if beat is not None and ctx.s.settings.playoff_seeding_tiebreaker == "H2H_RECORD":
        tied = np.abs(pct[:, :, None] - pct[:, None, :]) < 1e-9
        met = (beat + beat.transpose(0, 2, 1)) * tied
        among = (beat * tied).sum(axis=2) / np.maximum(met.sum(axis=2), 1e-9)
        among = np.where(met.sum(axis=2) > 0, among, 0.5)
    order = np.argsort(-(pct + 1e-4 * among + 1e-7 * points), axis=1)
    k = min(ctx.s.settings.playoff_teams, T)
    playoff_mps = sorted(mp for mp in ctx.s.settings.matchup_periods if mp > ctx.s.settings.regular_season_matchups)
    # Once the league has its playoff bracket, the playoffs are played from where they stand: the teams still
    # in it, the games as paired, and the results so far. Before that, the bracket is seeded from each
    # simulated season's standings.
    live = league_bracket(ctx, col, playoff_mps)
    if live is None:
        seeds = order[:, :k]  # (n, k) team columns by seed
        champion = _simulate_bracket(seeds, ids, mm, playoff_mps, rng, level)
    else:
        seeds = np.tile(np.array(live.field), (n, 1))  # the real field, best record first
        champion = _play_bracket(np.tile(np.array(live.slots), (n, 1)), ids, mm, playoff_mps[live.round:], rng,
                                 level, live.decided)

    out = {}
    reg = ctx.s.settings.regular_season_matchups
    for t in ctx.s.teams:
        c = col[t.id]
        made = (seeds == c).any(axis=1)
        seed_pos = np.where(seeds == c, np.arange(1, seeds.shape[1] + 1), 0).sum(axis=1)
        games = t.wins + t.losses + t.ties + left[t.id]
        exp_wins = t.wins + float(won[:, c].mean())
        out[t.id] = {
            "proj_wins": exp_wins,
            "proj_losses": games - t.ties - exp_wins,
            "proj_ties": t.ties,
            "proj_games": games,
            "byes": max(0, reg - games // per_week),
            "playoff_odds": float(made.mean()),
            "title_odds": float((champion == c).mean()),
            "avg_seed": float(seed_pos[made].mean()) if made.any() else 0.0,
        }
    return out


@dataclass
class LiveBracket:
    """The championship bracket as the league has it (team columns, as in simulate_season)."""
    field: list[int]  # every team that made the playoffs, best record first
    round: int  # index of the round being played (0 = the first)
    slots: list[int]  # that round's pairings, two slots a game; -1 is a bye
    decided: dict[tuple[int, frozenset], int]  # (matchup period, the two teams) -> winner, for games with a result


def league_bracket(ctx: AnalysisContext, col: dict[int, int], playoff_mps: list[int]) -> LiveBracket | None:
    """The playoffs as they stand, from the bracket games the league lists (ESPN marks them WINNERS_BRACKET;
    consolation games don't count). None before the bracket exists, for sources that don't say which games are
    bracket games, or when the listing isn't one this can read, so the caller seeds its own.

    The newest round listed is the one being played: its teams are the ones still alive, and the next round is
    listed only once this one has results. A first-round bye has no game, so teams missing from a first round
    that is short of the playoff field are the best records not in it.
    """
    s = ctx.s
    k = min(s.settings.playoff_teams, len(s.teams))
    games = [m for m in s.matchups if m.playoff_tier == WINNERS_BRACKET and m.matchup_period in playoff_mps]
    if not games or k < 2:
        return None
    current = max(m.matchup_period for m in games)
    rnd = playoff_mps.index(current)
    rounds = (k - 1).bit_length()
    if rnd >= rounds:
        return None
    units: list[tuple[int, int | None]] = [(m.home_team_id, m.away_team_id) for m in games
                                           if m.matchup_period == current]
    alive = [t for u in units for t in u if t is not None]
    expected = min(k, 2 ** (rounds - rnd))

    def record(tid: int) -> tuple[float, float]:
        t = s.team(tid)
        return (-(t.wins + 0.5 * t.ties) / max(t.wins + t.losses + t.ties, 1), -t.points_for)

    if rnd == 0 and len(alive) < expected:
        byes = sorted((t.id for t in s.teams if t.id not in alive), key=record)[: expected - len(alive)]
        units += [(t, None) for t in byes]
        alive += byes
    if len(alive) != expected or len(set(alive)) != len(alive) or len(units) != 2 ** (rounds - rnd - 1):
        return None
    if any(t not in col for t in alive):
        return None
    # Games in bracket order: the game with the best record's team meets the winner of the game with the worst.
    units.sort(key=lambda u: min(record(t) for t in u if t is not None))
    slots: list[int] = []
    for rank in _bracket_order(len(units)):
        a, b = units[rank - 1]
        slots += [col[a], col[b] if b is not None else -1]
    made = {t for m in games for t in (m.home_team_id, m.away_team_id) if t is not None} | set(alive)
    decided = {(m.matchup_period, frozenset((m.home_team_id, m.away_team_id))):
               m.home_team_id if m.winner == "HOME" else m.away_team_id
               for m in games if m.away_team_id is not None and m.winner in ("HOME", "AWAY")}
    return LiveBracket(field=[col[t] for t in sorted(made, key=record) if t in col], round=rnd, slots=slots,
                       decided=decided)


def _bracket_order(k: int) -> list[int]:
    """Standard seeding order for a bracket of size k (power of two): 1 v k, ..."""
    order = [1]
    while len(order) < k:
        size = len(order) * 2
        order = [x for s in order for x in (s, size + 1 - s)]
    return order


def _margin(mm: MatchupModel, a: int, b: int, mp: int, level_a, level_b, rng: np.random.Generator):
    """Simulated points margin of a over b with each team's projection scaled by its season level. Points
    already scored are fixed: scaling them too replayed a finished week (1,400-1,300 came out a loss in 30% of
    seasons) and blurred a week in progress."""
    ma, sa, va = mm.parts(a, mp)
    mb, sb, vb = mm.parts(b, mp)
    noise = math.sqrt(max(va + vb, 1.0)) * rng.standard_normal(np.shape(level_a))
    return (ma * level_a + sa) - (mb * level_b + sb) + noise


def _wins(mm: MatchupModel, a: int, b: int, mp: int, level_a, level_b, rng: np.random.Generator) -> np.ndarray:
    """Whether a beats b in each simulated season. A category matchup that ends level goes either way."""
    if mm.ctx.is_points:
        return _margin(mm, a, b, mp, level_a, level_b, rng) > 0
    noise = rng.standard_normal((len(level_a), len(mm.scale.categories)))
    margin = mm.category_margin(a, b, mp, noise, level_a, level_b)
    return (margin > 0) | ((margin == 0) & (rng.random(len(margin)) < 0.5))


def _simulate_bracket(seeds: np.ndarray, ids: list[int], mm: MatchupModel, playoff_mps: list[int],
                      rng: np.random.Generator, level: np.ndarray) -> np.ndarray:
    n, k = seeds.shape
    if k < 2:
        return seeds[:, 0] if k else np.full(n, -1)
    size = 1 << (k - 1).bit_length()
    order = _bracket_order(size)  # seed numbers, 1-based; seeds > k are byes
    slots = np.full((n, size), -1)
    for pos, sd in enumerate(order):
        if sd <= k:
            slots[:, pos] = seeds[:, sd - 1]
    return _play_bracket(slots, ids, mm, playoff_mps, rng, level)


def _play_bracket(slots: np.ndarray, ids: list[int], mm: MatchupModel, playoff_mps: list[int],
                  rng: np.random.Generator, level: np.ndarray,
                  decided: dict[tuple[int, frozenset], int] | None = None) -> np.ndarray:
    """Plays a bracket out from ``slots`` (simulations x slots of team columns, -1 a bye), one round per entry
    of ``playoff_mps``. A game in ``decided`` goes to its real winner."""
    col = {tid: c for c, tid in enumerate(ids)}
    rnd = 0
    while slots.shape[1] > 1:
        mp = playoff_mps[rnd] if rnd < len(playoff_mps) else (playoff_mps[-1] if playoff_mps else None)
        a, b = slots[:, 0::2], slots[:, 1::2]
        winner = np.where(b == -1, a, np.where(a == -1, b, -1))
        for j in range(winner.shape[1]):
            # The simulations with the same two teams in this game, played together.
            game = a[:, j] * len(ids) + b[:, j]
            for key in np.unique(game[winner[:, j] == -1]):
                rows = np.nonzero((game == key) & (winner[:, j] == -1))[0]
                ca, cb = int(a[rows[0], j]), int(b[rows[0], j])
                real = decided.get((mp, frozenset((ids[ca], ids[cb])))) if decided else None
                if real is not None:
                    winner[rows, j] = col[real]
                    continue
                a_won = (rng.random(len(rows)) < 0.5 if mp is None else
                         _wins(mm, ids[ca], ids[cb], mp, level[rows, ca], level[rows, cb], rng))
                winner[rows, j] = np.where(a_won, ca, cb)
        slots = winner
        rnd += 1
    return slots[:, 0]


def weekly_allplay(ctx: AnalysisContext) -> dict[int, dict[int, float]]:
    """Each team's all-play win rate in every regular-season week played, by week: its score against every other
    team's that week, ties as half. A team on a bye sits the week out, on both sides: nobody sets a lineup for a
    week without a game. Empty for category leagues and sources without scores."""
    if not ctx.is_points:
        return {}
    weeks: dict[int, dict[int, float]] = {}
    for m in ctx.s.matchups:
        if m.winner != "UNDECIDED" and m.away_team_id is not None \
                and m.matchup_period <= ctx.s.settings.regular_season_matchups:
            week = weeks.setdefault(m.matchup_period, {})
            week[m.home_team_id], week[m.away_team_id] = m.home_score, m.away_score
    out: dict[int, dict[int, float]] = {}
    for mp in sorted(weeks):
        week = weeks[mp]
        if not any(week.values()):
            continue
        out[mp] = {}
        for tid, score in week.items():
            others = [s for o, s in week.items() if o != tid]
            out[mp][tid] = sum((score > s) + 0.5 * (score == s) for s in others) / len(others)
    return out


def season_allplay(ctx: AnalysisContext, last: int | None = None) -> tuple[dict[int, float], int]:
    """Each team's average weekly_allplay over the weeks played (the ``last`` few of them, if given), and how many
    weeks that is."""
    weeks = weekly_allplay(ctx)
    played = sorted(weeks)[-last:] if last else sorted(weeks)
    rates: dict[int, list[float]] = {}
    for mp in played:
        for tid, rate in weeks[mp].items():
            rates.setdefault(tid, []).append(rate)
    return {tid: float(np.mean(r)) for tid, r in rates.items()}, len(played)


def league_strength(ctx: AnalysisContext, results: dict[int, WindowResult] | None = None,
                    with_sim: bool = True) -> list[TeamStrength]:
    results = results or season_windows(ctx)
    mm = MatchupModel(ctx, results)
    reg = ctx.s.settings.regular_season_matchups
    cur = ctx.s.current_matchup_period
    now = [m for m in ctx.s.matchups if m.matchup_period == cur and m.away_team_id is not None]
    # A week that's decided isn't one of the weeks ahead. A regular one is in the weeks played, so it would count twice,
    # and a final that's over would put the runner-up behind teams that missed it.
    first = cur + (bool(now) and all(m.winner != "UNDECIDED" for m in now))
    ahead = [mp for mp in ctx.remaining_mps() if mp >= first]
    future_reg = [mp for mp in ctx.remaining_mps(include_playoffs=False) if mp > cur] or ahead
    ids = [t.id for t in ctx.s.teams]

    def week_len(mp: int) -> float:
        return max(1.0, len(ctx.matchup_days(mp)) / 7) if mp > cur else weeks_left(ctx)

    # Points per week over full weeks still to come (normalised to 7 days): the regular season's, then the playoffs'.
    # In the season's last matchup there's nothing but the rest of the current one.
    full = [mp for mp in future_reg if mp > cur] or [mp for mp in ctx.remaining_mps() if mp >= cur]
    ppw = {}
    for tid in ids:
        vals = [results[tid].by_mp.get(mp, [0, 0])[0] / week_len(mp) for mp in full]
        ppw[tid] = float(np.mean(vals)) if vals else 0.0
    league_avg = float(np.mean(list(ppw.values()))) if ppw else 0.0

    # All-play expected win rate: over the next few weeks (this one counts what's already scored) and over the
    # rest of the regular season.
    pairs = list(combinations(ids, 2))
    playing = {t for m in now for t in (m.home_team_id, m.away_team_id)}
    on_bye = set(ids) - playing if playing else set()

    def expected_allplay(mps: list[int]) -> dict[int, float]:
        total, met = {tid: 0.0 for tid in ids}, {tid: 0 for tid in ids}
        for mp in mps:
            # Once this week is under way, a team on its bye has no score to compare: it sits the week out on
            # both sides, as in season_allplay. Otherwise it sank in the rankings every day the others scored.
            idle = on_bye if mp == cur else set()
            for a, b in pairs:
                if a in idle or b in idle:
                    continue
                p = mm.p_win(a, b, mp)
                total[a] += p
                total[b] += 1 - p
                met[a] += 1
                met[b] += 1
        return {tid: v / met[tid] if met[tid] else 0.5 for tid, v in total.items()}

    near_mps = ahead[:NEAR_WEEKS]
    near = expected_allplay(near_mps)
    allplay = expected_allplay(future_reg)

    # The weeks played count for SEASON_WEIGHT of the share of the regular season they make up, the projection
    # for the rest. Both are all-play, so a team isn't moved up or down by which opponents it happened to draw.
    # Without weekly scores all there is to go on is the record.
    so_far, weeks_played = season_allplay(ctx)
    form, form_weeks = season_allplay(ctx, FORM_WEEKS)
    yard = AllPlay(ctx, results) if not ctx.is_points else None
    season: dict[int, tuple[float | None, str | None, float]] = {}
    for t in ctx.s.teams:
        played = t.wins + t.losses + t.ties
        if t.id in so_far:
            season[t.id] = so_far[t.id], "all_play", SEASON_WEIGHT * min(1.0, weeks_played / max(reg, 1))
        elif played and not so_far:
            weeks = played / ctx.scoring.results_per_week
            season[t.id] = (t.wins + 0.5 * t.ties) / played, "record", SEASON_WEIGHT * weeks / max(reg, weeks)
        else:
            season[t.id] = None, None, 0.0

    def power(tid: int, projected: dict[int, float]) -> float:
        pct, _, weight = season[tid]
        return projected[tid] if pct is None else weight * pct + (1 - weight) * projected[tid]

    sim = simulate_season(ctx, mm) if with_sim else {}
    out = []
    for t in ctx.s.teams:
        ts = TeamStrength(team_id=t.id, name=t.name, abbrev=t.abbrev, owner=t.owner_name,
                          power_score=power(t.id, near), near_allplay=near[t.id], near_weeks=len(near_mps),
                          ros_score=power(t.id, allplay), projected_allplay=allplay[t.id], season_pct=season[t.id][0],
                          season_basis=season[t.id][1], season_weight=season[t.id][2],
                          recent_form=form.get(t.id), form_weeks=form_weeks if t.id in form else 0,
                          ppw=ppw[t.id], ppw_vs_avg=ppw[t.id] - league_avg,
                          wins=t.wins, losses=t.losses, ties=t.ties)
        if sim:
            for k, v in sim[t.id].items():
                setattr(ts, k, v)
        opp = next(((m.away_team_id if m.home_team_id == t.id else m.home_team_id) for m in ctx.s.matchups
                    if m.matchup_period == cur and t.id in (m.home_team_id, m.away_team_id)), None)
        if opp is not None and cur <= max(ctx.s.settings.matchup_periods or {0: []}):
            my, _ = mm.dist(t.id, cur)
            th, _ = mm.dist(opp, cur)
            ts.current = {"matchup_period": cur, "opponent_id": opp, "proj_score": my, "opp_proj_score": th,
                          "win_prob": mm.matchup_odds(t.id, opp, cur)}
        ts.explanation = explain_team(ctx, t.id, results, yard)
        ts.luck_ppw = ts.explanation.get("luck", {}).get("per_week")
        out.append(ts)
    for i, ts in enumerate(sorted(out, key=lambda x: (-x.ros_score, -x.power_score)), 1):
        ts.ros_rank = i
    out.sort(key=lambda x: (-x.power_score, -x.ros_score))
    for i, ts in enumerate(out, 1):
        ts.rank = i
    by_cover = sorted(out, key=lambda x: -x.explanation["depth"]["cover"])
    for i, ts in enumerate(by_cover, 1):
        ts.explanation["depth"]["cover_rank"] = i
    for ts in out:
        ts.explanation["strengths"], ts.explanation["weaknesses"] = _strengths(ctx, ts, len(out))
    _add_summaries(ctx, out)
    return out


def _cover(ctx: AnalysisContext, team_id: int, res: WindowResult) -> dict:
    """How well the bench covers for the team's best player: the share of what he adds that the lineup would keep
    if he never played, with nobody signed in his place."""
    top = max(res.points, key=lambda p: res.points[p], default=None)
    if top is None or res.points[top] <= 0:
        return {"cover": 0.0, "cover_player": None}
    r = season_roster(ctx, team_id, ctx.team_roster(team_id))
    own = [p for p in r.roster if p not in r.spare]
    all_of, without = (sum(ctx.project_window(ps, team_id=team_id, leaves=r.leaves, joins=r.joins, sits=sits).points.values())
                       for ps, sits in ((own, ()), ([p for p in own if p != top], (top,))))  # sits: not even in a game he's in now
    lost = all_of - without
    return {"cover": min(1.0, max(0.0, 1.0 - lost / res.points[top])), "cover_player": ctx.s.players[top].name}


def _strengths(ctx: AnalysisContext, ts: TeamStrength, teams: int) -> tuple[list[dict], list[dict]]:
    """What sets a team apart from the rest of the league, best and worst, each with the number behind it."""
    ex, good, bad = ts.explanation, [], []
    left = min(1.0, weeks_left(ctx))  # in the season's last days a rate per week is large, but little is left to gain

    def add(better: bool, kind: str, text: str) -> None:
        (good if better else bad).append({"kind": kind, "text": text})

    for s in ex.get("stat_breakdown", []):
        if abs(s["diff"]) * left >= 5:
            add(s["diff"] > 0, "stat", f"{s['stat']}: {s['diff']:+.0f} pts a week vs the league average")
    for c in sorted(ex.get("category_win_prob", []), key=lambda c: -abs(c["win_prob"] - 0.5)):
        if abs(c["win_prob"] - 0.5) >= CATEGORY_EDGE:
            add(c["win_prob"] > 0.5, "category", f"{c['category']}: wins it {c['win_prob']:.0%} of the time")
    d = ex["depth"]
    if teams >= 4 and d["cover_player"] and (d["cover_rank"] <= teams / 4 or d["cover_rank"] > teams - teams / 4):
        add(d["cover_rank"] <= teams / 4, "depth", f"Bench depth: would keep {d['cover']:.0%} of {d['cover_player']}'s "
            f"production without him ({_ordinal(d['cover_rank'])} of {teams})")
    empty = d["empty_slots_per_week"] - d["league_avg_empty"]
    if abs(empty) * left >= 2:
        add(empty < 0, "empty_slots", f"Leaves {d['empty_slots_per_week']:.0f} starting slots empty a week "
            f"(league average {d['league_avg_empty']:.0f})")
    hurt = sum(i["fp_lost"] for i in ex["injuries"]) / weeks_left(ctx)
    if hurt * left >= (20 if ctx.is_points else 0.5):
        names = ", ".join(i["name"] for i in ex["injuries"][:2])
        add(False, "injuries", f"Injuries: {names}" + (f", about {hurt:.0f} pts a week" if ctx.is_points else ""))
    games = ex["schedule"]["player_games_per_week"] - ex["schedule"]["league_avg"]
    if abs(games) * left >= 1.5:
        add(games > 0, "schedule", f"{games:+.1f} player games a week vs the league average")
    return good[:4], bad[:4]


def explain_team(ctx: AnalysisContext, team_id: int, results: dict[int, WindowResult], yard: AllPlay | None) -> dict:
    res = results[team_id]
    weeks = weeks_left(ctx)
    scoring = ctx.scoring
    ex: dict = {}
    # Stat breakdown (points leagues): weekly fantasy points from each scoring stat vs league average.
    if ctx.is_points:
        def by_stat(r: WindowResult) -> dict[str, float]:
            return {k: v / weeks for k, v in scoring.breakdown(r.stats).items()}

        mine = by_stat(res)
        avg = {}
        for r in results.values():
            for k, v in by_stat(r).items():
                avg[k] = avg.get(k, 0.0) + v / len(results)
        ex["stat_breakdown"] = sorted(
            ({"stat": k, "pts_per_week": mine[k], "league_avg": avg[k], "diff": mine[k] - avg[k]} for k in mine),
            key=lambda x: -abs(x["diff"]))
    else:
        # Over every week left, against every other team.
        shares = yard.categories(team_id, res)
        chance = shares.mean(axis=0) if len(shares) else np.full(len(ctx.scoring.categories), 0.5)
        ex["category_win_prob"] = [{"category": c, "win_prob": float(p)} for c, p, known in zip(
            ctx.scoring.categories, chance, CategoryScale(ctx.scoring.categories).modelled) if known]
    total = sum(res.points.values()) or 1.0
    top = sorted(res.points.items(), key=lambda x: -x[1])
    own = set(ctx.team_roster(team_id))
    ex["players"] = [
        {"player_id": pid, "name": ctx.s.players[pid].name, "per_week": v / weeks, "share": v / total,
         "starts": res.starts.get(pid, 0.0), "games": res.games.get(pid, 0.0),
         "pickup": pid not in own}  # a typical waiver pickup in an open, streamed or IR spot (fbb/rosters.py)
        for pid, v in top
    ]
    # Luck (points leagues): how far each player's points this season ran above or below what his chances were
    # worth (xFP), at the rate the optimal lineups will start him, so it reads in points per week like the rest.
    if ctx.is_points:
        luck = []
        for pid, starts in res.starts.items():
            pr = ctx.proj[pid]
            if pr.xfp_pg is not None and starts > 0:
                luck_pg = pr.tracked_fp_pg - pr.xfp_pg
                luck.append({"player_id": pid, "name": pr.name, "luck_pg": luck_pg, "per_week": luck_pg * starts / weeks})
        ex["luck"] = {"per_week": sum(x["per_week"] for x in luck) if luck else None,
                      "players": sorted(luck, key=lambda x: -abs(x["per_week"]))}
    all_empty = [r.empty_slot_games / weeks for r in results.values()]
    all_bench = [r.bench_games / weeks for r in results.values()]
    ex["depth"] = {
        "empty_slots_per_week": res.empty_slot_games / weeks,
        "league_avg_empty": float(np.mean(all_empty)),
        "bench_games_per_week": res.bench_games / weeks,
        "league_avg_bench": float(np.mean(all_bench)),
        **_cover(ctx, team_id, res),
    }
    # How much a week swings, and how much rides on the three best players.
    spread = [math.sqrt(v) / m for m, v in res.by_mp.values() if m > 0]
    ex["risk"] = {"week_swing": float(np.mean(spread)) if spread and ctx.is_points else None,
                  "top3_share": sum(v for _, v in top[:3]) / total}
    roster = ctx.team_roster(team_id)
    inj = []
    for pid in roster if ctx.days else ():  # with no games left, nobody misses any
        pr = ctx.proj[pid]
        if pr.games_lost >= 0.5:
            inj.append({"player_id": pid, "name": pr.name, "status": ctx.s.players[pid].injury_status,
                        "games_lost": pr.games_lost,
                        "fp_lost": pr.games_lost * ctx.value_pg[pid] * pr.availability})
    ex["injuries"] = sorted(inj, key=lambda x: -x["fp_lost"])
    games_week = sum(res.games.values()) / weeks
    league_games = float(np.mean([sum(r.games.values()) / weeks for r in results.values()]))
    ex["schedule"] = {"player_games_per_week": games_week, "league_avg": league_games}
    return ex


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _add_summaries(ctx: AnalysisContext, teams: list[TeamStrength]) -> None:
    left = min(1.0, weeks_left(ctx))  # as in _strengths
    for ts in teams:
        ex = ts.explanation
        bits = []
        if ts.near_weeks:
            ahead = "this week" if ts.near_weeks == 1 else f"over the next {ts.near_weeks} weeks"
            bits.append(f"Ranks {_ordinal(ts.rank)} {ahead} and {_ordinal(ts.ros_rank)} over the rest of the season")
        if ctx.is_points:
            bits.append(f"{'projects' if bits else 'Projects'} {ts.ppw:,.0f} pts/week the rest of the way "
                        f"({ts.ppw_vs_avg:+,.0f} vs league average)")
            sb = [s for s in ex.get("stat_breakdown", []) if abs(s["diff"]) * left >= 5]
            pos = [s for s in sb if s["diff"] > 0][:2]
            neg = [s for s in sb if s["diff"] < 0][:2]
            if pos:
                bits.append("edges in " + ", ".join(f"{s['stat']} ({s['diff']:+.0f})" for s in pos))
            if neg:
                bits.append("trails in " + ", ".join(f"{s['stat']} ({s['diff']:+.0f})" for s in neg))
        else:
            cw = sorted(ex.get("category_win_prob", []), key=lambda x: -x["win_prob"])
            if cw:
                bits.append("strongest in " + ", ".join(c["category"] for c in cw[:3]))
                bits.append("weakest in " + ", ".join(c["category"] for c in cw[-2:]))
        d = ex.get("depth", {})
        if d and (d["empty_slots_per_week"] - d["league_avg_empty"]) * left > 2:
            bits.append(f"leaves {d['empty_slots_per_week']:.0f} starting slots empty per week")
        if ex.get("injuries"):
            worst = ex["injuries"][0]
            lost = round(worst["games_lost"])
            bits.append(f"injury drag from {worst['name']} (about {lost} game{'' if lost == 1 else 's'})")
        sched = ex.get("schedule", {})
        if sched and abs(sched["player_games_per_week"] - sched["league_avg"]) >= 1.5:
            more = sched["player_games_per_week"] > sched["league_avg"]
            bits.append(("favourable" if more else "light") + " schedule volume")
        if ts.season_weight > 0:
            rec = f"{ts.wins}-{ts.losses}" + (f"-{ts.ties}" if ts.ties else "")
            if ts.season_basis == "all_play":
                bits.append(f"{rec}, with weekly scores that beat {ts.season_pct:.0%} of the league so far "
                            f"({ts.season_weight:.0%} of the power score)")
            else:
                bits.append(f"the {rec} record counts for {ts.season_weight:.0%} of the power score")
        ex["summary"] = "; ".join(bits) + "."
