"""AnalysisContext: everything the team-level models need, precomputed once per snapshot.

Holds player projections, per-day play probabilities over the rest of the
season, lineup-slot masks and per-game values, and exposes
``project_window`` -- the day-by-day optimal-lineup simulation that every
team-level feature (rankings, suggestions, trades) is built on.
"""

from __future__ import annotations

import math
from collections.abc import Collection
from dataclasses import dataclass, field

import numpy as np

from .boxscore import STATS, event_rates, fp_weights, role_shock_var, week_moments
from .constants import IR_STATUSES, NON_STARTING_SLOTS
from .lineup import SlotModel, fill_ins, solve_day
from .models import LeagueSnapshot, ScoringSettings
from .projections import LISTED, PlayerProjection, ProjectionEngine, climb_factors, opening_factor, return_factor
from .schedule import clock_left, game_state, period_for_date, period_to_matchup, remaining_days
from .valuation import CategoryValuer


# Uncertainty beyond each game's own spread, for points leagues. A player's level over one matchup week
# moves together across his games (role, form, and the projection's own error), and a whole roster can
# run hot or cold together in a week. Without them weekly win odds were overconfident and 80% ranges held
# 70% of the time; with them, 80% (scripts/backtest_sims.py: 192 synthetic leagues, 2023-24 to 2025-26).
PLAYER_WEEK_CV = 0.10
TEAM_WEEK_CV = 0.06
# Except early in a season, when rosters don't run hot or cold together: with the full swing from the opener,
# 80% ranges held 90% of week-1 scores and 86% of week 2's, and win odds in weeks 1-3 were too timid
# (calibration slope 1.33). So the roster-wide swing grows in: TEAM_WEEK_CV x (1 - exp(-g / TEAM_WEEK_RAMP_GAMES)),
# g = the league's games per team before the week, nearly full by week 8. Ranges then held 83% and 79%, the
# slope was 1.15 and weekly log loss 0.0009 lower; ramps of 4 and 12 games did worse (96 local synthetic leagues).
TEAM_WEEK_RAMP_GAMES = 8.0
# The end of the season is harder to call: from mid February on stars rest, teams out of the race shut players down
# and the projections run high. A single week's odds take this extra roster-wide swing from the share of the NBA
# season gone when it starts (the season simulation doesn't: it draws every team's level already). Without it the
# last three regular-season weeks had a calibration slope of 0.86 and the two playoff rounds 0.63 (said 75%, won
# 67%; 80% ranges held 58%).
LATE_WEEK_CV = ((0.80, 0.10), (0.62, 0.06))

# A player who isn't hurt rarely misses his next game or two: the injuries that would keep him out are mostly
# on the report already. Games further off carry more of the season's injury risk. So a healthy player's
# chance of missing his next game is MISS_NEXT_FLOOR + MISS_NEXT_GAME x his season-level rate (1 - availability),
# and climbs back to the season rate as exp(-j / MISS_RAMP_GAMES) fades, j = his team's games from now.
# Fitted on 2023-24 to 2025-26 game logs (scripts/backtest_sims.py): healthy rotation players missed 8% of
# their next two games against 24% a season. Not after an injury: players back from one miss more than the
# season rate, not less.
MISS_NEXT_GAME = 0.30
MISS_NEXT_FLOOR = 0.0
MISS_RAMP_GAMES = 9.0
# Healthier still at the season's start, with the injury report fresh from camp: healthy players missed their
# team's 2nd to 6th games 15-25% less often than the ramp says, and in 2026-27 all 90 rostered players ESPN listed
# as active before their team's opener played it (the ramp alone expected 6.9 to sit, this 2.8). So in his
# team's n-th game of the season (0 = the opener) a healthy player's chance of missing is scaled by
# 1 - SEASON_START_MISS_CUT x exp(-n / SEASON_START_GAMES).
# Fitted on 2023-24 to 2025-26 game logs; without it, synthetic leagues started 3% too few player-games in week 1.
SEASON_START_MISS_CUT = 0.6
SEASON_START_GAMES = 2.0
# Somebody on a fantasy roster is nearly always hurt, so from the next matchup on an IR slot has a use whoever is in it
# today. Of the healthy players worth a roster spot at the start of a week in 2023-24 to 2025-26 (77,044 pairs of
# weeks), 11% were listed out a week later, 15% two weeks, 18% four, 20% seven and 23% twelve weeks later. That's the
# climb of a chance to miss a game (MISS_NEXT_GAME), to a level of HURT_LATER. On a 13-man roster somebody is out 4
# times in 5 a week from now, and 9 in 10 from the third week on. One level for everyone: with the roster's own, who a
# team streams this week would move its rest of season.
HURT_LATER = 0.23

# Teammates of a player who sits score more, and those who play his position most of all: his minutes go to them.
# A teammate t's share of his team's output, s_t = his FP/G over the sum of the team's top TEAM_CORE, stands for what
# leaves with him, counted 1 + (TEAMMATE_SAME_SPOT / TEAMMATE_BOOST) x o times for a player whose positions overlap
# his by o (1 for the same spot, 1/2 one spot over, 0 from two on: _overlap). On a day t is expected to sit with
# probability q_t(d) = 1 - p_play, a player in a role of m minutes is projected at x (1 + TEAMMATE_BOOST x r x
# sum_t s_t q_t(d)), r = (TEAMMATE_REF_MPG / m) ** TEAMMATE_ROLE_POWER, capped at TEAMMATE_ROLE_CAP. His projection
# already holds the games t sat among his own recent ones, so it's also divided by
# (1 + TEAMMATE_BOOST x r x sum_t s_t w_t(d)). w_t(d) blends two things:
# t's season miss rate plus TEAMMATE_RECENT_SCALE of how far his rate of sitting in this player's last games
# (fading over TEAMMATE_HALF_LIFE_GAMES) ran above it, and t's everyday chance of sitting on day d (q_t(d) with any
# known absence taken out), worth TEAMMATE_PRIOR_GAMES games. So with nothing to go on a team with nobody hurt comes
# out even on every day, and a player who's been filling in for a star is projected lower once the star is back,
# though not all the way: fill-ins keep part of the role. The factor stays within 1 / (1 + TEAMMATE_CAP) to
# 1 + TEAMMATE_CAP. Today's injury report says who sits, so today's factor counts in full; who sits on a later day is
# itself a guess, so only TEAMMATE_AHEAD of it does. A boost of 0 turns it off.
# Fitted on the 57,705 games players with a real role played in 2023-24 to 2025-26 against who really sat
# (scripts/backtest_teammates.py), each season scored by a fit on the other two. With 30% or more of a team's output
# out, its players scored 1.32 times their plain projection, 1.15 times what the factor before 7.4 said (it didn't
# know positions) and 1.01 times what this one says; with 10-20% of it out at their own position, 1.23, 1.13 and
# 1.00; with a teammate back, 0.90, 0.95 and 1.00. RMSE 13.375 FP without a factor, 13.220 with the old one, 13.132
# with this one, lower in all three seasons. From the start of a week, before anyone knows who will sit, the full
# factor overshot (players projected 20-40% up scored 19% more), and 0.6 to 0.7 of it had the lowest error every season.
# Letting the whole recent rate count (TEAMMATE_RECENT_SCALE 1) left returns at 0.962; t's season miss rate in place
# of his everyday chance with no games to go on put week 1 at 0.914 of what players scored (0.938 without the
# factor), and his next games' everyday chance for every day lifted later games.
TEAMMATE_BOOST = 0.60
TEAMMATE_SAME_SPOT = 1.2
TEAMMATE_REF_MPG = 24.0
TEAMMATE_ROLE_POWER = 2.5
TEAMMATE_ROLE_CAP = 5.0
TEAMMATE_HALF_LIFE_GAMES = 10.0
TEAMMATE_PRIOR_GAMES = 3.0
TEAMMATE_RECENT_SCALE = 0.6
TEAMMATE_CAP = 1.0
TEAMMATE_AHEAD = 0.7
# The app shows a player's teammate effect (teammate_effect) once it moves his next 7 days by this many % or more.
TEAMMATE_SHOW_PCT = 3.0
TEAM_CORE = 10
UNUSED_MAX_OWNED_PCT = 10.0  # a player who hasn't played in weeks but is on more ESPN teams than this is on his way back
LINEUPS_KEPT = 40_000  # solved days kept per league, about 1 KB each; one team's trade finder uses about 16,000
SPOTS = {"PG": 1.0, "SG": 2.0, "SF": 3.0, "PF": 4.0, "C": 5.0}


def _spot(positions: list[str]) -> float:
    """Where he plays on a line from point guard to center, nan if unknown."""
    spots = [SPOTS[p] for p in positions if p in SPOTS]
    return sum(spots) / len(spots) if spots else math.nan


def _overlap(a: float, b: float | np.ndarray) -> np.ndarray:
    """How much two players share a position, 0 to 1, by how far apart their spots are."""
    return np.nan_to_num(np.maximum(0.0, 1.0 - np.abs(a - b) / 2.0))


@dataclass
class Mates:
    """A pro team's players as teammates() needs them: a row per player, and a column per day the team plays."""
    ids: list[str]
    days: list[int]
    share: np.ndarray  # of the team's output
    spot: np.ndarray
    miss: np.ndarray  # his season miss rate
    sits: np.ndarray  # his chance of sitting each day
    everyday: np.ndarray  # the same without a known absence
    played: list[set[int]]  # the days of his recent games


@dataclass
class MateTerms:
    """What teammates() worked out for a player: his k, and a row per teammate and column per day for how much more
    he's expected to sit than the player's projection holds, as a share of the team's output."""
    k: float
    ids: list[str]
    days: list[int]
    parts: np.ndarray


@dataclass
class WindowResult:
    mean: float = 0.0
    var: float = 0.0
    by_mp: dict[int, list[float]] = field(default_factory=dict)  # mp -> [mean, var]
    starts: dict[str, float] = field(default_factory=dict)  # expected games started (incl. fill-ins)
    points: dict[str, float] = field(default_factory=dict)  # expected value contributed
    games: dict[str, float] = field(default_factory=dict)  # expected games played (started or not)
    stats: dict[str, float] = field(default_factory=dict)  # expected counting stats from started games
    roster: list[str] = field(default_factory=list)  # who it was projected with
    stats_by_mp: dict[int, dict[str, float]] = field(default_factory=dict)
    # A category league's weeks: the mean and covariance of the team's box-score totals (boxscore.STATS order).
    moments: dict[int, tuple[np.ndarray, np.ndarray]] = field(default_factory=dict)
    empty_slot_games: float = 0.0
    bench_games: float = 0.0
    days: list[dict] = field(default_factory=list)
    cuts: dict[str, tuple[int, str | None]] = field(default_factory=dict)  # roster_cuts: dropped -> (day, who returned)


@dataclass
class Returns:
    """What the returns of its injured players do to a full team (AnalysisContext.returns)."""
    # Who it should expect to drop: player -> (first day gone, who came back, None when it's over its limit anyway).
    cuts: dict[str, tuple[int, str | None]] = field(default_factory=dict)
    # From each day its players change: whoever might have to go -> (the injured it depends on, how many players can be
    # out without that making room for him, how many of the others are healthy today and could be hurt by then).
    goes: list[tuple[int, dict[str, tuple[tuple[str, ...], int, int]]]] = field(default_factory=list)

    def on(self, day: int) -> dict[str, tuple[tuple[str, ...], int, int]]:
        return next((goes for first, goes in reversed(self.goes) if first <= day), {})


class AnalysisContext:
    def __init__(self, snapshot: LeagueSnapshot, projections: dict[str, PlayerProjection] | None = None,
                 model=None):
        self.s = snapshot
        self.proj = projections if projections is not None else ProjectionEngine(snapshot, model).project_all()
        self.scoring = snapshot.settings.scoring
        self.is_points = self.scoring.kind == "points"
        # What each box-score event is worth in fantasy points, to match every player's game-to-game spread
        # (category leagues use ESPN's default points for it).
        self.w_fp = fp_weights(self.scoring if self.is_points else ScoringSettings())
        self._events: dict[str, tuple[np.ndarray, float]] = {}
        self.slots = SlotModel(snapshot.settings.roster_slots)
        self.days = remaining_days(snapshot)
        self.reg_days = remaining_days(snapshot, through_playoffs=False)
        self.day_to_mp = period_to_matchup(snapshot)
        self.team_days: dict[str, set[int]] = {}
        for p, teams in snapshot.schedule.games.items():
            if p < snapshot.current_period:
                continue
            for t in teams:
                self.team_days.setdefault(t, set()).add(p)
        self.cat_valuer = None if self.is_points else CategoryValuer(self)
        self.value_pg: dict[str, float] = {}
        self.mask: dict[str, int] = {}
        for pid, pr in self.proj.items():
            p = snapshot.players[pid]
            self.mask[pid] = self.slots.mask_for(p.eligible_slots, p.positions)
            self.value_pg[pid] = pr.fp_pg if self.is_points else self.cat_valuer.value_pg(pid)
        # Slots everyone fits (UT): sharing one of these says nothing about two players' positions.
        self.flex_mask = ~0
        for m in self.mask.values():
            self.flex_mask &= m or ~0
        self._ros_value: dict[tuple[str, int, bool], float] = {}
        self._returned: dict[str, np.ndarray] = {}
        self._stays: dict[tuple, dict[int, float]] = {}
        self._hurt_later: dict[int, np.ndarray] = {}
        self._pplay: dict[str, dict[int, float]] = {}
        self._back: dict[str, dict[int, float]] = {}
        self._form: dict[str, dict[int, float]] = {}
        self._games_of: dict[str, list[tuple[int, float, float, float]]] = {}
        # Lineups solved so far, from any window: who's available, at what value and chance -> (lineup, bench, fill-ins).
        self._lineups: dict[tuple, tuple[dict[str, int], list[str], dict[str, float]]] = {}
        self._team_played: dict[str, int] = {}
        self._league_gp: float | None = None
        self._rostered = {e.player_id: t.id for t in snapshot.teams for e in t.roster}  # player -> his fantasy team
        self._first_day: dict[str, int] = {}
        self._locked: dict[int, dict[str, int | None]] = {}
        self._under_way: dict[int, dict[str, tuple[float, float, float]]] = {}
        self._feed_today: set[str] | None = None
        self._pro_rosters: dict[str, list[str]] | None = None
        self._mates_of: dict[str, Mates | None] = {}
        self._mate_terms: dict[str, MateTerms] = {}  # by player, for teammate_effect

    def events(self, pid: str) -> tuple[np.ndarray, float]:
        """A player's box-score events per game and the variance of his role shock (fbb/boxscore.py)."""
        if pid not in self._events:
            pr = self.proj[pid]
            rates = event_rates(pr.per_game)
            self._events[pid] = rates, role_shock_var(rates, pr.fp_sd, self.w_fp)
        return self._events[pid]

    # -- availability ----------------------------------------------------------

    def back_by(self, pid: str) -> dict[int, float]:
        """period -> the chance he's back from an absence by that game of his team's. Empty when he isn't out. Someone
        hurt in today's game has minutes in it, so his absence starts with the next one and today isn't listed."""
        if pid not in self._back:
            pr = self.proj[pid]
            chances: list[float] = []
            if pr.chance_back or pr.games_out:
                full = int(pr.games_out)  # a set number of games: the last one can be a part, half a game for a coin flip
                chances = pr.chance_back or [0.0] * full + [1.0 - (pr.games_out - full)]
            first = self.s.current_period + bool(self._minutes_today(pid))
            days = sorted(d for d in self.team_days.get(self.s.players[pid].pro_team, ()) if d >= first) if chances else ()
            self._back[pid] = {d: chances[k] if k < len(chances) else 1.0 for k, d in enumerate(days)}
        return self._back[pid]

    def p_play(self, pid: str) -> dict[int, float]:
        """period -> probability the player plays that day (0 when his team is idle)."""
        if pid in self._pplay:
            return self._pplay[pid]
        p = self.s.players[pid]
        pr = self.proj[pid]
        days = sorted(self.team_days.get(p.pro_team, ()))
        out: dict[int, float] = {}
        miss = 1 - pr.availability
        near = min(miss, MISS_NEXT_FLOOR + MISS_NEXT_GAME * miss)
        back = self.back_by(pid)
        hurt = bool(back) or (p.injury_status or "ACTIVE").upper() in LISTED
        team_gp = self.team_games_played(p.pro_team)
        for k, d in enumerate(days):
            if hurt:
                out[d] = pr.availability * back.get(d, 1.0)
            else:
                fresh = 1 - SEASON_START_MISS_CUT * math.exp(-(team_gp + k) / SEASON_START_GAMES)
                out[d] = 1 - (miss - (miss - near) * math.exp(-k / MISS_RAMP_GAMES)) * fresh
        # Once today's game has started he's either in it or not, and it's over for good at the buzzer: what he
        # has scored is already in the matchup totals. How much of it is left is today_left, in his form.
        today = self.s.current_period
        if out.get(today):
            state = self.today_state(p.pro_team)
            if state == "final":
                out[today] = 0.0
            elif self._minutes_today(pid):
                out[today] = 1.0
            elif state == "live" and p.pro_team in self._teams_with_minutes():
                # Others in his game have minutes and he has none: less likely to play by the minute, and taken as
                # sitting from halftime.
                out[today] *= max(0.0, 2 * clock_left(self.s.schedule, today, p.pro_team, self.s.fetched_at) - 1)
        self._pplay[pid] = out
        return out

    def _minutes_today(self, pid: str) -> float:
        return sum(g.minutes for g in self.s.players[pid].recent_games
                   if g.season == self.s.settings.season and g.period == self.s.current_period)

    def _teams_with_minutes(self) -> set[str]:
        """Pro teams the source has given minutes for today."""
        if self._feed_today is None:
            self._feed_today = {self.s.players[pid].pro_team for pid in self.proj if self._minutes_today(pid)}
        return self._feed_today

    def today_left(self, pid: str) -> float:
        """Share of a player's game today still to be played: 1 before tip-off, 0 once he's played his usual
        minutes or the clock has run out."""
        team, today = self.s.players[pid].pro_team, self.s.current_period
        if today not in self.team_days.get(team, ()):
            return 1.0
        left = clock_left(self.s.schedule, today, team, self.s.fetched_at) if self.today_state(team) == "live" else 1.0
        played = self._minutes_today(pid)
        return min(left, max(0.0, 1 - played / max(self.proj[pid].mpg, 1.0))) if played else left

    def started(self, pid: str) -> bool:
        """Whether his game today has tipped off."""
        team = self.s.players[pid].pro_team
        return self.s.current_period in self.team_days.get(team, ()) and (
            self.today_state(team) in ("live", "final") or self._minutes_today(pid) > 0)

    def under_way(self, team_id: int) -> dict[str, tuple[float, float, float]]:
        """The games today that have started with a player of the team's in them: player -> his game, as in _games()."""
        if team_id not in self._under_way:
            today = self.s.current_period
            self._under_way[team_id] = {
                pid: (q, f, again) for pid in self.team_roster(team_id) if self.started(pid)
                for d, q, f, again in self._games(pid) if d == today}
        return self._under_way[team_id]

    def locked_today(self, team_id: int) -> dict[str, int | None]:
        """A team's players whose game today has started, which locks them where they are: player -> the lineup
        slot he holds (an index into slots.slots), or None on the bench, where nothing he does counts. Empty when
        the source doesn't say who's in the lineup."""
        if team_id in self._locked:
            return self._locked[team_id]
        roster = self.s.team(team_id).roster
        out: dict[str, int | None] = {}
        if any(e.slot not in NON_STARTING_SLOTS for e in roster):
            free = list(range(self.slots.n))
            for e in roster:
                if e.player_id not in self.s.players or not self.started(e.player_id):
                    continue
                if e.slot in NON_STARTING_SLOTS:
                    out[e.player_id] = None
                    continue
                j = next((j for j in free if self.slots.slots[j] == e.slot), None)
                if j is not None:
                    free.remove(j)
                    out[e.player_id] = j
        self._locked[team_id] = out
        return out

    def form(self, pid: str) -> dict[int, float]:
        """period -> his expected output that day relative to his projection: below 1 in his first games of
        the season and his first games back from an absence (the opening and return dips in fbb/projections.py,
        the opening dip deeper and longer for a rookie and a second-year player in a small role), above 1 later in
        the season for a young player still climbing, counting from the games he has played and after those he's
        expected to miss. Days not listed are 1."""
        if pid in self._form:
            return self._form[pid]
        pr = self.proj[pid]
        days = sorted(self.team_days.get(self.s.players[pid].pro_team, ()))
        back = self.back_by(pid)
        out = self._comeback_form(pr, sorted(back), back) if back else {}
        sound = [d for d in days if d not in back]  # every game, or just today's when he was hurt in it
        if sound:
            rookie = "rookie" in pr.flags
            missed, since = (pr.games_missed, 0) if pr.games_missed else (pr.back_from, pr.games_back)
            climbs = climb_factors(pr.games_played, pr.availability, len(sound), pr.climb)
            for k, d in enumerate(sound):
                f = (opening_factor(pr.games_played + k + 1, rookie, pr.rookie_minutes_dip, pr.second_year_dip)
                     * return_factor(since + k + 1, missed))
                if f > 0.999 and not pr.climb:
                    break
                out[d] = f * climbs[k]
        for d, f in self.teammates(pid).items():
            out[d] = out.get(d, 1.0) * f
        today = self.s.current_period
        if self.today_left(pid) < 1:  # a game under way has only its remaining part to give
            out[today] = out.get(today, 1.0) * self.today_left(pid)
        self._form[pid] = out
        return out

    @staticmethod
    def _comeback_form(pr: PlayerProjection, days: list[int], back: dict[int, float]) -> dict[int, float]:
        """form() for a player who's out, before the teammate factor: his expected output each day if he plays it, over
        the games he could have come back in. The longer he was away and the fewer games since, the further below his
        projection."""
        n, rookie = len(days), "rookie" in pr.flags
        chance = np.array([back[d] for d in days])
        nth = np.arange(1, n + 1)  # his games since coming back
        settled = np.array([opening_factor(pr.games_played + j, rookie, pr.rookie_minutes_dip, pr.second_year_dip)
                            for j in nth.tolist()]) * climb_factors(pr.games_played, pr.availability, n, pr.climb)
        total = np.zeros(n)
        for r, p in enumerate(np.diff(chance, prepend=0.0).tolist()):  # the chance that game r is his first back
            if p > 1e-9:
                away = pr.games_missed + r
                missed, since = (away, 0) if away else (pr.back_from, pr.games_back)
                total[r:] += p * settled[: n - r] * return_factor(since + nth[: n - r], missed)
        return {d: total[k] / chance[k] for k, d in enumerate(days) if chance[k] > 1e-9}

    def teammates(self, pid: str) -> dict[int, float]:
        """period -> his output that day relative to his projection from teammates sitting (TEAMMATE_BOOST):
        above 1 when someone who takes a share of his team's output is expected to miss, below 1 when one who
        missed his recent games is expected back. Days not listed are 1."""
        if not TEAMMATE_BOOST:
            return {}
        p, pr = self.s.players[pid], self.proj[pid]
        m = self._mates(p.pro_team)
        if m is None or pr.mpg <= 0 or m.ids == [pid]:
            return {}
        k = TEAMMATE_BOOST * min(TEAMMATE_ROLE_CAP, (TEAMMATE_REF_MPG / max(pr.mpg, 1.0)) ** TEAMMATE_ROLE_POWER)
        share = m.share * (1 + TEAMMATE_SAME_SPOT / TEAMMATE_BOOST * _overlap(_spot(p.positions), m.spot))
        if pid in m.ids:
            share[m.ids.index(pid)] = 0.0
        # What his projection already holds of each teammate sitting. From his recent games, newest first: how often
        # each sat in them, shrunk toward his season miss rate (TEAMMATE_RECENT_SCALE). With no games to go on, each
        # one's everyday chance of sitting that day, without his known absence, so a team with nobody hurt comes out
        # even. The two blend as his games add up, the latter worth TEAMMATE_PRIOR_GAMES.
        season = self.s.settings.season
        mine = sorted((g.period for g in p.recent_games if g.season == season and g.team == p.pro_team), reverse=True)
        w = [0.5 ** (j / TEAMMATE_HALF_LIFE_GAMES) for j in range(len(mine))]
        lam = sum(w) / (sum(w) + TEAMMATE_PRIOR_GAMES)
        sat = np.array([sum(wj for wj, d in zip(w, mine) if d not in played) for played in m.played]) / (sum(w) or 1.0)
        recent = share * (m.miss + TEAMMATE_RECENT_SCALE * (sat - m.miss))
        held = lam * recent[:, None] + (1 - lam) * share[:, None] * m.everyday
        parts = share[:, None] * m.sits - held
        base = held.sum(axis=0)
        f = np.clip((1 + k * (base + parts.sum(axis=0))) / (1 + k * base), 1 / (1 + TEAMMATE_CAP), 1 + TEAMMATE_CAP)
        f = 1 + self._sure(m.days) * (f - 1)
        self._mate_terms[pid] = MateTerms(k, m.ids, m.days, parts)
        return {d: x for d, x in zip(m.days, f.tolist()) if abs(x - 1) > 1e-3}

    def _sure(self, days: list[int]) -> np.ndarray:
        """How much of the teammate factor counts each day: all of it today, TEAMMATE_AHEAD of it later."""
        return np.where(np.array(days) == self.s.current_period, 1.0, TEAMMATE_AHEAD)

    def _mates(self, team: str) -> Mates | None:
        """A pro team's players with something to give, worked out once for everyone on it."""
        if team not in self._mates_of:
            ids = [t for t in self._roster_of(team) if self.proj[t].fp_pg > 0]
            days = sorted(self.team_days.get(team, ()))
            total, season = self._team_output(team), self.s.settings.season
            sits, everyday = np.zeros((2, len(ids), len(days)))
            for i, t in enumerate(ids):
                pt = self.p_play(t)
                sits[i] = [1 - pt.get(d, 0.0) for d in days]
                everyday[i] = 1 - self.proj[t].availability if self.back_by(t) else sits[i]
            self._mates_of[team] = Mates(
                ids, days, np.array([self.proj[t].fp_pg for t in ids]) / total,
                np.array([_spot(self.s.players[t].positions) for t in ids]),
                np.array([1 - self.proj[t].availability for t in ids]), sits, everyday,
                [{g.period for g in self.s.players[t].recent_games if g.season == season and g.team == team} for t in ids],
            ) if ids and days else None
        return self._mates_of[team]

    def teammate_effect(self, pid: str, days: list[int]) -> dict | None:
        """How teammates sitting (or coming back) move his projection over `days` (the app's next 7 days).

        {"pct": the change in his expected points over his games in `days`, in %; "out": the teammates whose
        absence lifts him; "back": those whose return lowers him}, each a list of (pid, games he misses in
        `days`), biggest part first, at most 3. None when the change is under TEAMMATE_SHOW_PCT: the factor is
        applied either way (form()), this only decides what the app explains."""
        if pid not in self._mate_terms:
            self.form(pid)  # works out teammates(pid) and keeps its terms
        terms = self._mate_terms.get(pid)
        if terms is None:
            return None
        pp = self.p_play(pid)
        mine = [d for d in days if pp.get(d, 0) > 0]
        weight = sum(pp[d] for d in mine)
        if not weight:
            return None
        factors = self.teammates(pid)
        pct = 100 * (sum(pp[d] * factors.get(d, 1.0) for d in mine) / weight - 1)
        if abs(pct) < TEAMMATE_SHOW_PCT:
            return None
        # A teammate is named when his part alone moves the factor by half of TEAMMATE_SHOW_PCT or more.
        cols = [terms.days.index(d) for d in mine]
        effect = terms.parts[:, cols] @ (np.array([pp[d] for d in mine]) * self._sure(mine)) * terms.k / weight
        part = dict(zip(terms.ids, effect.tolist()))
        bar = TEAMMATE_SHOW_PCT / 200

        def named(ts: list[str]) -> list[tuple[str, float]]:
            out = []
            for t in ts[:3]:
                team = self.s.players[t].pro_team
                pt, own = self.p_play(t), self.team_days.get(team, set())
                if self.today_state(team) == "final":  # tonight's game is no longer one to miss
                    own = own - {self.s.current_period}
                out.append((t, round(sum(1 - pt.get(d, 0.0) for d in days if d in own), 1)))
            return out

        return {"pct": round(pct, 1),
                "out": named(sorted((t for t in part if part[t] >= bar), key=lambda t: -part[t])),
                "back": named(sorted((t for t in part if part[t] <= -bar), key=lambda t: part[t]))}

    def _out_of_rotation(self, pid: str) -> bool:
        """Healthy as far as ESPN says, but he hasn't played in his team's last 10 games or more than a quarter of
        its season, and nobody has him: retired or never used. His team isn't waiting for him to come back. A star
        cleared to return today looks the same on paper, but fantasy teams kept him."""
        pr, p = self.proj[pid], self.s.players[pid]
        gp = self.team_games_played(p.pro_team)
        return "inactive" in pr.flags or (
            pr.games_missed >= 10 and pr.games_played < 0.25 * gp
            and pid not in self._rostered and (p.ownership_pct or 0) < UNUSED_MAX_OWNED_PCT
            and (p.injury_status or "ACTIVE").upper() not in LISTED)

    def _roster_of(self, team: str) -> list[str]:
        """The players with projections on a pro team (none for free agents), without those it doesn't use."""
        if self._pro_rosters is None:
            self._pro_rosters = {}
            for t_pid in self.proj:
                tm = self.s.players[t_pid].pro_team
                if tm and tm != "FA" and not self._out_of_rotation(t_pid):
                    self._pro_rosters.setdefault(tm, []).append(t_pid)
        return self._pro_rosters.get(team, [])

    def _team_output(self, team: str) -> float:
        """The FP/G of a pro team's top TEAM_CORE players: the output the shares in teammates() divide."""
        return sum(sorted((self.proj[t].fp_pg for t in self._roster_of(team)), reverse=True)[:TEAM_CORE])

    def team_games_played(self, team: str) -> int:
        """A pro team's games this season before today."""
        if team not in self._team_played:
            self._team_played[team] = sum(1 for p, teams in self.s.schedule.games.items()
                                          if p < self.s.current_period and team in teams)
        return self._team_played[team]

    def team_week_cv(self) -> float:
        """The roster-wide week swing (TEAM_WEEK_CV), smaller in the season's first weeks."""
        if TEAM_WEEK_RAMP_GAMES <= 0:
            return TEAM_WEEK_CV
        if self._league_gp is None:  # the league's games per team before today
            games = self.s.schedule.games
            teams = len({t for ts in games.values() for t in ts}) or 30
            self._league_gp = sum(len(ts) for p, ts in games.items() if p < self.s.current_period) / teams
        return TEAM_WEEK_CV * (1 - math.exp(-self._league_gp / TEAM_WEEK_RAMP_GAMES))

    def late_week_cv(self, mp: int) -> float:
        """The extra swing of a single week near the end of the season (LATE_WEEK_CV)."""
        days, games = self.s.settings.matchup_periods.get(mp), self.s.schedule.games
        if not days or not games:
            return 0.0
        first, last = min(games), max(games)
        gone = (min(days) - first) / max(last - first, 1)
        return next((cv for share, cv in LATE_WEEK_CV if gone >= share), 0.0)

    def today_state(self, team: str) -> str | None:
        """"upcoming", "live" or "final" for an NBA team's game today, as of the snapshot (None: can't tell)."""
        return game_state(self.s.schedule, self.s.current_period, team, self.s.fetched_at)

    def first_day(self, pid: str) -> int:
        """First day a player can play for a fantasy team: today if he's on one. A pickup waits for his waiver
        claim to clear (when ESPN says it processes, else the league's whole waiver period), and can't join a
        game that has already tipped off."""
        if pid in self._first_day:
            return self._first_day[pid]
        today = self.s.current_period
        p = self.s.players[pid]
        day = today
        if pid not in self._rostered:
            if p.on_waivers:
                clears = period_for_date(self.s.schedule, p.waiver_clears.date()) if p.waiver_clears else None
                day = max(today, clears if clears is not None else today + math.ceil(self.s.settings.waiver_hours / 24))
            if day == today and (self.today_state(p.pro_team) in ("live", "final") or any(
                    g.period == today and g.season == self.s.settings.season for g in p.recent_games)):
                day = today + 1
        self._first_day[pid] = day
        return day

    # -- roster limits ---------------------------------------------------------------

    def back_on(self, pid: str) -> float:
        """The first day of the fantasy season he can play and is more likely back than not, or infinity without one."""
        back, play = self.back_by(pid) or dict.fromkeys(self.days, 1.0), self.p_play(pid)
        return min((d for d in self.days if play.get(d, 0.0) > 0 and back.get(d, 0.0) >= 0.5), default=math.inf)

    def roster_capacity(self, team_id: int, roster: list[str]) -> int:
        """How many players a team can hold today: its active slots plus the IR slots its injured can take."""
        slots = self.s.settings.roster_slots
        active = sum(n for code, n in slots.items() if code != "IR")
        on_ir = {e.player_id for e in self.s.team(team_id).roster if e.slot == "IR"}
        injured = sum(1 for p in roster if self.s.players[p].injury_status in IR_STATUSES or p in on_ir)
        return active + min(slots.get("IR", 0), injured)

    def returned(self, pid: str) -> np.ndarray:
        """The chance an injured player, or one in an IR slot, has played again by each of self.days."""
        if pid not in self._returned:
            back, play = self.back_by(pid), self.p_play(pid)
            by_day = [(back.get(d, 0.0) if back else 1.0) if play.get(d, 0.0) > 0 else 0.0 for d in self.days]
            self._returned[pid] = np.maximum.accumulate(by_day)
        return self._returned[pid]

    def roster_cuts(self, team_id: int, roster: list[str], leaves: dict[str, int] | None = None,
                    joins: dict[str, int] | None = None) -> dict[str, tuple[int, str | None]]:
        """Players a team should expect to drop when an injured player comes back: player -> (first day gone, who
        came back)."""
        return self.returns(team_id, roster, leaves, joins).cuts

    def returns(self, team_id: int, roster: list[str], leaves: dict[str, int] | None = None,
                joins: dict[str, int] | None = None) -> Returns:
        """Who a team has to drop as its injured players come back.

        A team holds its active slots plus one IR slot per injured player it can stash there (OUT or IR, or
        already in its IR slot, where ESPN leaves him whatever his status), and only until his first game back.
        Then it's a player over the limit, so its weakest player from that day on goes: the one who came back,
        if that's him. Without this a returning IR player and everyone else played all season: a phantom extra
        player, worth 35-50 points a week in a real league, and a trade for an injured player looked 50 points a
        week better than it was. Nobody knows the day of a return, or who gets hurt next and takes the IR slot
        (hurt_later), so everyone it could push out is here with what that depends on, and stays() gives his chance
        of being on the team. A player counts only while he's on it: from the day he joins (``joins``, or his waiver
        claim clearing) until the day he leaves (``leaves``). Over its limit today, a team drops someone for good. A
        pickup who joins for a later matchup and doesn't fit plays only while somebody is out (fbb/rosters.py).
        """
        leaves, joins, res = leaves or {}, joins or {}, Returns()
        ir = self.s.settings.roster_slots.get("IR", 0)
        active = sum(self.s.settings.roster_slots.values()) - ir
        roster = [p for p in dict.fromkeys(roster) if p in self.proj]
        if len(roster) <= active or not self.days:
            return res
        on_ir = {e.player_id for e in self.s.team(team_id).roster if e.slot == "IR"}
        likely = {p: self.back_on(p) for p in roster if self.s.players[p].injury_status in IR_STATUSES or p in on_ir}
        # Those likely to be back come first. The rest might be: it's taken to happen when half their chance of it has.
        injured = sorted(likely, key=lambda p: (likely[p], -self.returned(p)[-1]))
        back = {p: self.days[int(np.argmax(self.returned(p) >= self.returned(p)[-1] / 2))] if likely[p] == math.inf else likely[p]
                for p in injured}
        since = {p: max(self.first_day(p), joins.get(p, 0)) for p in roster}
        firsts = sorted({self.s.current_period, *since.values(), *leaves.values()})
        for first, until in zip(firsts, [*firsts[1:], math.inf]):
            # Whoever went for good stays gone, however the roster changes after it.
            goes: dict[str, tuple[tuple[str, ...], int, int]] = {p: ((), 0, 0) for p, (_, back) in res.cuts.items() if back is None}
            later = self.day_to_mp.get(first, 0) > self.s.current_matchup_period
            here = [p for p in roster if since[p] <= first < leaves.get(p, math.inf) and res.cuts.get(p, (0, ""))[1] is not None]
            out = [p for p in injured if p in here]
            for returning in (None, *out):  # a team over its limit as it is, then each return
                if returning is not None:
                    if not self.returned(returning)[-1]:
                        break
                    out = out[1:]
                day = first if returning is None else max(back[returning], first)
                while len(here) > active + min(ir, len(out)):
                    worst = min([p for p in here if p not in out] or here, key=lambda p: self.ros_value(p, day, back=True))
                    here.remove(worst)
                    out_first = len(here) - active  # this many can be out without making room for him
                    never = out_first >= ir or (returning is None and not later)
                    goes[worst] = ((), 0, 0) if never else (
                        tuple(p for p in injured if p in here), out_first, sum(p not in likely for p in here))
                    if likely[returning] < until if returning is not None else not later:
                        res.cuts.setdefault(worst, (day, returning))
            res.goes.append((first, goes))
        return res

    def stays(self, pid: str, returns: Returns) -> dict[int, float] | None:
        """day -> the chance a player is on the team, for one there might be no room for (once he's back, if he's
        injured himself). None for everyone else."""
        key = tuple((first, goes.get(pid)) for first, goes in returns.goes)
        if not any(goes for _, goes in key):
            return None
        if key not in self._stays:
            chance = np.ones(len(self.days))
            for first, goes in key:
                now = np.array(self.days) >= first
                chance[now] = 1.0 if goes is None else self._room_for(*goes)[now]
            self._stays[key] = dict(zip(self.days, chance.tolist()))
        return self._stays[key]

    def _room_for(self, injured: tuple[str, ...], n: int, healthy: int) -> np.ndarray:
        """The chance that more than n players are out on each of self.days: the injured who aren't back yet, and any of
        ``healthy`` others hurt by then."""
        out = np.zeros((len(injured) + 1, len(self.days)))  # the chance that this many of the injured are
        out[0] = 1.0
        for p in injured:
            back = self.returned(p)
            out[1:] = out[1:] * back + out[:-1] * (1 - back)
            out[0] *= back
        others = self.hurt_later(healthy)
        return sum(still * others[max(n + 1 - k, 0)] for k, still in enumerate(out))

    def hurt_later(self, healthy: int) -> np.ndarray:
        """The chance that at least m of ``healthy`` players who are fine today are listed out on each of self.days: a row
        for each m from 0 to the league's IR slots (HURT_LATER). Nobody is during the current matchup, whose injuries
        are known."""
        if healthy not in self._hurt_later:
            games = self.s.schedule.games
            teams = len({t for ts in games.values() for t in ts}) or 30
            ahead = np.cumsum([0, *(len(games.get(d, ())) for d in self.days)])[:-1] / teams  # a team's games before each day
            q = HURT_LATER * (1 - (1 - MISS_NEXT_GAME) * np.exp(-ahead / MISS_RAMP_GAMES))
            q[[self.day_to_mp.get(d, 0) <= self.s.current_matchup_period for d in self.days]] = 0.0
            fewer, rows = np.zeros(len(q)), [np.ones(len(q))]
            for m in range(max(self.s.settings.roster_slots.get("IR", 0), 1)):
                fewer = fewer + math.comb(healthy, m) * q ** m * (1 - q) ** (healthy - m)
                rows.append(np.maximum(1 - fewer, 0.0))
            self._hurt_later[healthy] = np.stack(rows)
        return self._hurt_later[healthy]

    def expected_games(self, pid: str, days: list[int] | None = None) -> float:
        pp = self.p_play(pid)
        days = self.days if days is None else days
        today = self.s.current_period  # a game under way counts for the part still to be played
        return sum(pp.get(d, 0.0) * (self.today_left(pid) if d == today else 1.0) for d in days)

    def output_games(self, pid: str, start: int = 0, back: bool = False) -> float:
        """His expected games from ``start`` to the end of the fantasy season, each counted at his form that day.
        The NBA plays on after a league's last matchup: those games are worth nothing here. ``back``: if he's over
        his injury by then."""
        form = self.form(pid)
        pp, by = self.p_play(pid), self.back_by(pid) if back else {}
        return sum(pp.get(d, 0.0) / (by.get(d) or 1.0) * form.get(d, 1.0) for d in self.days if d >= start)

    def ros_value(self, pid: str, start: int = 0, back: bool = False) -> float:
        """What he's worth to a fantasy team from ``start`` on (from his first_day, for a pickup): value per game
        x output_games."""
        key = pid, start, back
        if key not in self._ros_value:
            self._ros_value[key] = self.value_pg[pid] * self.output_games(pid, max(start, self.first_day(pid)), back)
        return self._ros_value[key]

    # -- the core simulation ------------------------------------------------------

    def _games(self, pid: str) -> list[tuple[int, float, float, float]]:
        """The games he may play from today on: (day, the chance he does, his form that day, how much likelier he is to
        play it when he has played one before it: an injured player who's back stays back)."""
        if pid not in self._games_of:
            form, back = self.form(pid), self.back_by(pid)
            self._games_of[pid] = [(d, q, form.get(d, 1.0), q * (1 / back.get(d, 1.0) - 1))
                                   for d, q in self.p_play(pid).items() if q > 0]
        return self._games_of[pid]

    def _solved(self, key: tuple, cands: list[tuple[str, float, int]], plays: dict[str, tuple[float, float, float]],
                val: dict[str, float]) -> tuple[dict[str, int], list[str], dict[str, float]]:
        """A day's best lineup, its bench in the order it's used, and the bench's expected starts for starters who
        sit. Kept by ``key`` (who's available, at what value and chance), which every window shares."""
        solved = self._lineups.get(key)
        if solved is None:
            lineup = solve_day(cands, self.slots.n)
            bench = sorted((c for c in cands if c[0] not in lineup), key=lambda c: -val[c[0]])
            fills = fill_ins({j: 1 - plays[pid][0] for pid, j in lineup.items()}, [(p, plays[p][0], m) for p, _, m in bench])
            if len(self._lineups) >= LINEUPS_KEPT:
                self._lineups.clear()
            self._lineups[key] = solved = lineup, [c[0] for c in bench], fills
        return solved

    def project_window(self, roster: list[str], days: list[int] | None = None, collect_days: bool = False,
                       track_stats: bool | None = None, team_id: int | None = None,
                       leaves: dict[str, int] | None = None, joins: dict[str, int] | None = None,
                       sits: Collection[str] = ()) -> WindowResult:
        """Expected fantasy output of ``roster`` over ``days`` with an optimal daily lineup.

        Starters are chosen by expected value. When a starter sits (injury,
        rest), the best playing bench player who fits fills the vacancy; that
        depth value is credited in expectation (lineup.fill_ins). With ``team_id``, a
        game today that has started belongs to the team he was on at tip-off, in the
        slot he's in, whatever a move does to the roster; and the roster keeps to that
        team's limits: when an injured player comes back with no room, its
        weakest player goes, so he plays only as long as that hasn't happened
        (returns). Pickups play from their first_day. ``leaves`` are players
        who stay only until a day: the one dropped for a waiver claim plays
        until the claim clears. ``joins`` are pickups planned for a later day.
        ``sits`` are on the team but don't play.
        """
        days = self.days if days is None else days
        track_stats = (not self.is_points) if track_stats is None else track_stats
        res = WindowResult()
        leaves, joins = leaves or {}, joins or {}
        roster = [pid for pid in roster if pid in self.proj]
        res.roster = roster
        returns = self.returns(team_id, roster, leaves, joins) if team_id is not None else Returns()
        res.cuts = returns.cuts
        n_slots = self.slots.n
        today = self.s.current_period
        tonight = team_id is not None and today in days
        under_way = {p: g for p, g in self.under_way(team_id).items() if p not in sits} if tonight else {}
        people = roster + [pid for pid in under_way if pid not in roster]
        val = {pid: self.value_pg[pid] for pid in people}
        fp = {pid: self.proj[pid].fp_pg for pid in people}
        sd = {pid: self.proj[pid].fp_sd for pid in people}
        locked = self.locked_today(team_id) if tonight else {}
        # day -> player -> (chance he plays, his form, how much likelier after playing before: _games)
        playing: dict[int, dict[str, tuple[float, float, float]]] = {d: {} for d in days}
        for pid in roster:
            if pid in sits:
                continue
            start, gone = max(self.first_day(pid), joins.get(pid, 0)), leaves.get(pid, math.inf)
            stays = self.stays(pid, returns)
            for d, prob, f, again in self._games(pid):
                if start <= d < gone and d in playing:
                    here = 1.0 if stays is None else stays.get(d, 1.0)
                    if here > 1e-6 and not (tonight and d == today and self._rostered.get(pid) != team_id and self.started(pid)):
                        playing[d][pid] = prob * here, f, again * here
        if under_way:
            playing[today].update(under_way)
        # matchup period -> player -> his games in the lineup: at his form (sums of q f, q f^2 and the variance of
        # whether he starts them, q the chance he does) and as they are.
        volume: dict[int, dict[str, list[float]]] = {}

        for d in days:
            held = locked if d == today else {}
            taken = sum(1 << j for j in held.values() if j is not None)
            plays = playing[d]
            cands, fixed, key = [], {}, [taken]
            for pid, (prob, f, _) in plays.items():
                if pid not in held:
                    value = val[pid] * f * prob
                    cands.append((pid, value, self.mask[pid] & ~taken))
                    key += pid, round(value, 3), round(prob, 3)
                elif held[pid] is not None:
                    fixed[pid] = held[pid]
                else:
                    continue
                res.games[pid] = res.games.get(pid, 0.0) + prob * (self.today_left(pid) if d == today else 1.0)
            if not cands and not fixed:
                continue  # no games: not a lineup failure
            lineup, bench, fills = self._solved(tuple(key), cands, plays, val)
            mp = self.day_to_mp.get(d, 0)
            res.empty_slot_games += n_slots - len(lineup) - bin(taken).count("1")
            starting = {**lineup, **fixed}
            contributors = [(pid, plays[pid][0]) for pid in starting]
            for pid in bench:
                q = fills.get(pid, 0.0)
                res.bench_games += plays[pid][0] - q
                if q > 0:
                    contributors.append((pid, q))
            week = volume.setdefault(mp, {})
            for pid, q in contributors:
                left = self.today_left(pid) if d == today else 1.0
                if left <= 0:
                    continue
                prob, f, again = plays[pid]
                s = week.setdefault(pid, [0.0, 0.0, 0.0, 0.0])
                # Whether he starts tonight, and for an injured player its covariance with his games before it.
                s[2] += q * (1 - q) * f * f + 2 * s[0] * f * again * q / prob
                # f holds the share of a game under way that's left, and the spread shrinks with its square root.
                s[0] += q * f
                s[1] += q * f * f / left
                s[3] += q * left
            if collect_days:
                res.days.append({
                    "period": d,
                    "matchup_period": mp,
                    "starters": [{"player_id": pid, "slot": self.slots.slots[j]}
                                 for pid, j in sorted(starting.items(), key=lambda x: x[1])],
                    "bench": list(bench),
                    "expected": sum(q * fp[pid] * plays[pid][1] for pid, q in contributors),
                })
        team_cv = self.team_week_cv()
        for mp, players in volume.items():
            mean = var = 0.0
            for pid, (qf, qff, spread, starts) in players.items():
                m = fp[pid] * qf
                mean += m
                # Night to night, whether he plays, and his level over a week's games, which moves together.
                var += sd[pid] ** 2 * qff + fp[pid] ** 2 * spread + (PLAYER_WEEK_CV * m) ** 2
                res.starts[pid] = res.starts.get(pid, 0.0) + starts
                res.points[pid] = res.points.get(pid, 0.0) + qf * val[pid]
            var += (team_cv * mean) ** 2  # and so does the whole roster's
            res.by_mp[mp] = [mean, var]
            res.mean += mean
            res.var += var
            if not track_stats or not players:  # nobody: the games left are all but over
                continue
            events = [self.events(pid) for pid in players]
            g = np.array(list(players.values()))
            totals, cov = week_moments(np.stack([r for r, _ in events]), np.array([v for _, v in events]),
                                       g[:, 0], g[:, 1], g[:, 2], PLAYER_WEEK_CV, team_cv)
            res.moments[mp] = totals, cov
            res.stats_by_mp[mp] = dict(zip(STATS, totals.tolist()))
            for stat, x in res.stats_by_mp[mp].items():
                res.stats[stat] = res.stats.get(stat, 0.0) + x
        if not track_stats:
            # Totals of counting stats from started games (used for explanations).
            # On each day's form, as his points are, so the lines add up to them.
            for pid, points in res.points.items():
                q = points / val[pid] if val[pid] else res.starts.get(pid, 0.0)
                for stat, x in self.proj[pid].per_game.items():
                    res.stats[stat] = res.stats.get(stat, 0.0) + q * x
        return res

    # -- convenience ---------------------------------------------------------------

    def matchup_days(self, mp: int, from_today: bool = True) -> list[int]:
        days = self.s.settings.matchup_periods.get(mp, [])
        if from_today:
            return [d for d in days if d >= self.s.current_period]
        return list(days)

    def remaining_mps(self, include_playoffs: bool = True) -> list[int]:
        reg = self.s.settings.regular_season_matchups
        mps = []
        for mp, days in sorted(self.s.settings.matchup_periods.items()):
            if not include_playoffs and mp > reg:
                continue
            if days and max(days) >= self.s.current_period:
                mps.append(mp)
        return mps

    def ros_points(self, pid: str) -> float:
        return self.proj[pid].fp_pg * self.output_games(pid)

    def team_roster(self, team_id: int, include_ir: bool = True) -> list[str]:
        t = self.s.team(team_id)
        return [e.player_id for e in t.roster if e.player_id in self.proj and (include_ir or e.slot != "IR")]
