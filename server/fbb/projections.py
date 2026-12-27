"""Player projections: statistics first, news second.

Order of operations for every player (each step is recorded for the UI):

  1. Preseason sources
       SPS     2-season weighted, regressed, age-adjusted rates (baseline.py)
       ESPN    published preseason projection, when available
       ML      LightGBM residual model over the SPS baseline (ml/model.py)
     combined with convex weights learned in the backtest (scripts/train_model.py).
  2. In-season update. Gamma-Poisson shrinkage: the preseason rate acts as K
     minutes of prior evidence (K per stat, estimated from backtest error), and
     this season's games are added with exponential recency decay. Early in a
     season, last season's closing games are added too, behind this season's
     and at a reduced weight. Both fade as this season's games add up, and
     never drop out. A player's first games of a season run below his projection (the opening
     dip, deeper and longer for a rookie): their minutes count scaled back up,
     and the weekly windows (fbb/context.py) project his own first games below it.
  3. Bounded adjustments (news layer). Only structured signals are used and
     each is capped:
       injury status / return date -> his chance of being back each game (availability only)
       new team                    -> a note only, no change
       manual override             -> minutes x [0.85, 1.15]
     Total minutes adjustment is clamped to [-20%, +15%]. Free-text news is
     displayed, never parsed into numbers (except return-time phrases in an
     official injury note, which only set games missed).
"""

from __future__ import annotations

import math
import re
from bisect import bisect_left, bisect_right
from dataclasses import asdict, dataclass, field
from datetime import date
from itertools import accumulate

import numpy as np

from .baseline import (
    FALLBACK_LEAGUE_RATES,
    RATE_STATS,
    line_rates,
    league_rates,
    oreb_share,
    per_game_from_rates,
    rates_from_per_game,
    split_rebounds,
)
from .boxscore import OREB_SHARE
from .constants import season_games
from .ml.features import build_features
from .ml.model import ProjectionModel
from .models import GameLog, LeagueSnapshot, Player, ScoringSettings, SeasonLine
from .schedule import period_for_date, remaining_days
from .xfp import XfpModel, xfp_per_game

DEFAULT_ENSEMBLE = {"sps": 0.4, "espn": 0.4, "ml": 0.2}
DEFAULT_PRIOR_MINUTES = {
    "REB": 900, "AST": 900, "STL": 2500, "BLK": 1800, "TO": 1500, "FGM": 900, "FGMI": 900, "FTM": 1200,
    "FTMI": 2500, "3PM": 1200, "3PMI": 1200, "DD": 2000, "TD": 4000, "PF": 1200,
}
# In-season weighting: scripts/backtest_recency.py compared these settings.
# The replay uses final ensemble weights, can load final learned prior strengths,
# and informed tuning on evaluated seasons; its differences are exploratory.
MINUTES_PRIOR_GAMES = 8.0
RATE_HALF_LIFE_GAMES = 25.0
MINUTES_HALF_LIFE_GAMES = 10.0
PRIOR_STRENGTH_SCALE = 1.0  # multiplier on the learned per-stat prior strengths (the backtest tests 2.0)
# Last season's closing games. ESPN returns each player's last 20 team games, so for the first weeks of a
# season they reach back into the previous one. They are already inside last season's line in the
# preseason projection, so the last 10 count at a quarter of a current game's weight, as the oldest
# evidence. In the same backtest this cut the error 1.3% in 2025-26 (2% over each player's first 0-3 games) and
# 0.1% in 2024-25; half weight did better in 2025-26 but worse in 2024-25, and all 20 games worse in both.
CARRYOVER_GAMES = 10
CARRYOVER_RATE_WEIGHT = 0.25
CARRYOVER_MINUTES_WEIGHT = 0.25
# Games after which this season alone counts: never. Until 7.4 the preseason projection and the closing games
# dropped out at 15. That made the projection of the rest of the season worse in all three seasons tested
# (scripts/backtest_recency.py, where a finite number brings the old rule back).
SEASON_ONLY_AFTER_GAMES = math.inf
# A player's first games of a season fall short of his projection: in 2023-24 to 2025-26, players who played
# their team's opener scored 9% below it in game 1, 7% in games 2-3 and 3% in games 4-8, then level. About 3/5
# of it is minutes, the rest output per minute. His n-th game is projected at (1 - OPENING_DIP_MINUTES x e) x
# (1 - OPENING_DIP_RATE x e), e = exp(-(n - 1) / OPENING_GAMES), in the weekly windows (fbb/context.py). The
# update counts his first games' minutes scaled back up by the same dip; their output per minute counts as it
# happened, which already takes part of the dip into the projection for his next games, hence a short dip.
# Tuned in scripts/backtest_sims.py's weekly projections: opening-week per-game projections had run 6-11% above
# what players scored, and this setting left rest-of-season error (scripts/backtest_recency.py) no worse in
# any season. Scaling per-minute output up too made it worse once the preseason prior drops out.
OPENING_DIP_MINUTES = 0.07
OPENING_DIP_RATE = 0.05
OPENING_GAMES = 2.0
# His first games back from an absence fall short too, by more the longer he was out: in 2023-24 to 2025-26, his
# first game back after missing one team game was 0.96 of his projection, 0.89 after three or four, 0.85 after
# seven to nine, 0.83 after 10-19 and 0.75 after 20-29, which also lasted longer (0.73 over three games).
# Nearly all of it is minutes. His j-th game back after missing L team games is projected at
# 1 - RETURN_DIP x ln(1 + L) x exp(-(j - 1) x RETURN_MISSED_PER_GAME / L): it fades over a game for every 8 he
# missed. It multiplies the opening dip, which is the same thing after the offseason: a player whose season
# starts late has both: his games 1-5 were 0.86 of his projection, now projected at 0.85 (game 1: 0.67, 0.74
# projected; the opening dip alone said 0.94 and 0.88). The update counts
# those games' minutes scaled back up. Fitted on mid-season returns in scripts/backtest_sims.py's weekly inputs.
RETURN_DIP = 0.07
RETURN_MISSED_PER_GAME = 8.0
# A player with no NBA minutes in the last two seasons (a rookie, mostly) has a deeper, longer dip of his own
# on top: his n-th game is also x (1 - ROOKIE_DIP_MINUTES x r) minutes and (1 - ROOKIE_DIP_RATE x r) output per
# minute, r = exp(-(n - 1) / ROOKIE_GAMES). In 2023-24 to 2025-26 rookies' first games ran about half their
# preseason minutes and 43% of its fantasy points, and they kept climbing for weeks, so the update read their
# early games as a smaller role than they grew into: after 5-20 games their rest-of-season FP/G ran 7-15% above
# projection. The update counts a rookie's early minutes scaled back up by his dip (output per minute as it
# happened, like everyone's). In the weekly windows the minutes part is scaled by how far his minutes so far
# fall short of his preseason projection (PlayerProjection.rookie_minutes_dip): a rookie already playing a full
# role has no minutes left to climb, and with the whole dip rookies who played 28+ minutes in their first five
# games were projected at 0.85 of their next ten (0.94 scaled). Chosen on rest-of-season FP/G after 0-20 games,
# for every rookie and for those projected for 20+ minutes (docs/METHODOLOGY.md 1.5.2): rookies' error
# 5.24 -> 5.00, 4.31 -> 4.01, 4.62 -> 4.39 FP/G, and their next four games projected at 1.03-1.08 of what they
# scored after 0-12 games (1.05-1.65 without it).
ROOKIE_DIP_MINUTES = 0.30
ROOKIE_DIP_RATE = 0.20
ROOKIE_GAMES = 8.0
# A second-year player (NBA minutes last season but none the season before) climbs too, by more the smaller his
# role. In 2023-24 to 2025-26, against his own mid-season level, second-year players' minutes ran 0.76 in game 1,
# 0.86 in games 2-3 and 0.91 in games 4-5 (veterans 0.94, 0.97, 0.99): 0.45, 0.71 and 0.79 for those projected
# under 15 minutes, and no dip for those projected 28+. The update read those games as the role: after 3-10 games,
# their rest-of-season FP/G was projected at 0.91-0.93 of what they scored (veterans 1.00). His n-th game's
# minutes are also x (1 - SECOND_YEAR_DIP_MINUTES x s x r), r = exp(-(n - 1) / SECOND_YEAR_GAMES), with s = 1 for a
# preseason projection of SECOND_YEAR_FULL_DIP_MPG minutes or less, 0 from SECOND_YEAR_NO_DIP_MPG, linear between.
# The update counts his early minutes scaled back up by it, like a rookie's. Unlike rookies' (5% high), second-year
# players' preseason minutes match their season average (0.98), dip included, so the level the update starts from
# is the preseason projection over his dip's average across the games he's projected to play. Chosen on
# rest-of-season and next-10-game FP/G after 0-20 games, for every second-year player in ESPN's 1,000-player pool
# (docs/METHODOLOGY.md 1.5.2): their error 4.28 -> 4.16 and 4.72 -> 4.63 FP/G, and after 3-10 games projected at
# 0.96-0.98 of what they scored; everyone else's unchanged. The 28-minute end keeps established second-year
# starters at their level; fading over 8 games gained as much there but missed more in the weekly windows.
SECOND_YEAR_DIP_MINUTES = 0.40
SECOND_YEAR_GAMES = 5.0
SECOND_YEAR_FULL_DIP_MPG = 15.0
SECOND_YEAR_NO_DIP_MPG = 28.0
# Years in the league set how a season goes. Against the same player's games 21-40, his fantasy points in games 1-10
# and 61-82 ran 0.77 and 1.17 for rookies, 0.83 and 1.13 in year two, 0.89 and 1.16 in year three, 0.94 and 1.09 in
# year four, 0.95 and 1.05 in years five and six, 0.97 and 1.00 from year seven (ESPN's 1,000-player pool, 2023-24 to
# 2025-26). Three things follow from that (docs/METHODOLOGY.md 1.5.2), scored on rest-of-season and next-10-game FP/G
# for every player after 0-50 games, over his team's games left. Together error fell 4.212 -> 4.181 and 4.820 -> 4.801
# FP/G, and the average experience group's gap from 1.00 fell from 0.041 to 0.019:
# - Climb: a rookie's output rises by CLIMB_FIRST_YEAR from his game CLIMB_START_GAME to CLIMB_FULL_GAME, a sixth less
#   each year after, none from year seven. It's what brings young players toward 1.00, and it doesn't lower error: on
#   its own the gap fell to 0.028 and error moved +0.005 (-0.008 to +0.018). See climb_factors for how it counts.
# - Third- and fourth-year players have an opening dip too, a share of a second-year player's (EARLY_DIP_BY_YEAR).
# - From year seven a player's minutes run 2-4% below his projection in every season: he's projected at
#   VETERAN_MINUTES of them, LONG_VETERAN_MINUTES from year LONG_VETERAN_YEARS. Nearly all the error gain is this:
#   -0.082 FP/G in years 7-10 and -0.114 from year 11.
# These aren't fits to totals: a flat multiplier by years in the league brought totals to 1.00 and raised the error.
CLIMB_FIRST_YEAR = 0.15
EARLY_DIP_BY_YEAR = {3: 0.5, 4: 0.25}
VETERAN_MINUTES = 0.98
LONG_VETERAN_MINUTES = 0.97
LONG_VETERAN_YEARS = 11
CLIMB_YEARS = 6
CLIMB_START_GAME = 20
CLIMB_FULL_GAME = 60
CLIMB_MINUTES_SHARE = 0.6

# Games missed for a status that says so itself (a doubtful player sits three times in four). Everyone else on the
# injury report comes back along the curve below.
STATUS_GAMES = {"SUSPENSION": 3.0, "DOUBTFUL": 0.75, "QUESTIONABLE": 0.4}
# An injured player comes back gradually. ESPN's return date is the first day he might play, not the day he does: 3% of
# these players played in a game before it, 21% in the first game after it and 41% in the fifth. So the chance that he's
# back by his team's k-th game, counted from the next one or from the first after the date, is 1 / (1 + exp(-x)):
#   x = BACK_LEVEL's first number + its second x ln(k) + its third x ln(1 + team games missed in a row so far)
#       + BACK_DATED when a date (or a note) puts games in between, or BACK_ONE_GAME / k after a single missed game
# (and it never falls from one game to the next). Once back he plays at his usual availability. Fitted on 203 archived
# copies of ESPN's injury report, January 2024 to December 2026, and the games that followed: 15,000 listings of players
# projected for 10+ minutes. With each season scored by the others' fit, the squared error on whether a listed-out player
# plays each of his next ten games is 0.149, 0.162, 0.155 and 0.136, against 0.198, 0.196, 0.189 and 0.173 for a fixed
# number of games (the date, else the note or four).
BACK_LEVEL = {"OUT": (0.33, 0.77, -0.18), "INJURY_RESERVE": (0.33, 0.77, -0.18), "DAY_TO_DAY": (2.08, 0.37, -0.75)}
BACK_DATED = -0.65
BACK_ONE_GAME = 1.6
LISTED = {*STATUS_GAMES, *BACK_LEVEL}  # every status on the injury report
MINUTES_ADJ_FLOOR, MINUTES_ADJ_CAP = -0.20, 0.15
# The game-to-game spread of fantasy points grows slowly with the level (ESPN default points): about 11 for a 10
# point player and 16 for a 50 point one. A constant share of the average (0.51) said 26 for the latter.
GAME_SD_BASE, GAME_SD_SLOPE, GAME_SD_GAMES = 10.2, 0.11, 20.0
# Attempts that last season's percentage is worth against this season's (decayed) ones.
FT_PRIOR_ATTEMPTS = 150.0
THREE_PRIOR_ATTEMPTS = 200.0
NEW_TEAM_GAMES = 10  # how long a player counts as new to his team
INACTIVE_SEASONS = 2  # with no NBA minutes in this many past seasons or this one, he isn't projected to play
MANUAL_LIMIT = 0.15


@dataclass
class SourceEstimate:
    source: str
    weight: float
    mpg: float
    availability: float | None
    fp_pg: float
    per_game: dict[str, float]


@dataclass
class Adjustment:
    kind: str
    label: str
    detail: str
    minutes_pct: float = 0.0
    games_out: float = 0.0


@dataclass
class PlayerProjection:
    player_id: str
    name: str
    pro_team: str
    positions: list[str]
    mpg: float
    availability: float
    games_out: float  # his team's games until he's more likely back than not (or the number he's set to miss)
    per_game: dict[str, float]
    fp_pg: float
    fp_sd: float
    preseason_fp_pg: float
    season_fp_pg: float | None
    recent_fp_pg: float | None
    games_played: int
    # This season's absences, for the dip in his first games back: team games he has missed in a row up to now (all
    # of his team's games so far if he hasn't played yet), else the absence he last came back from and his games since.
    games_missed: int = 0
    # The chance that he's back by each of his team's games left, the next one first (return_chances). Empty for a
    # player who isn't hurt, or who misses a set number of games (games_out).
    chance_back: list[float] = field(default_factory=list)
    back_from: int = 0
    games_back: int = 0
    sources: list[SourceEstimate] = field(default_factory=list)
    adjustments: list[Adjustment] = field(default_factory=list)
    ml_explanation: list[dict] = field(default_factory=list)
    in_season_weight: float = 0.0
    carryover_games: int = 0  # last season's closing games in the update
    carryover_weight: float = 0.0
    # Season to date per NBA.com: fantasy points per game as they happened and as his opportunities were
    # worth (xFP). The gap is luck, which the projection already discounts.
    tracked_fp_pg: float | None = None
    xfp_pg: float | None = None
    flags: list[str] = field(default_factory=list)
    # A rookie's minutes dip still ahead of him in the weekly windows: 1 before his first game, 0 once his
    # minutes so far reach his preseason projection.
    rookie_minutes_dip: float = 0.0
    # A second-year player's minutes dip in his first game of the season, by his preseason role (0 for everyone else).
    second_year_dip: float = 0.0
    # How much his output is expected to climb from game CLIMB_START_GAME to CLIMB_FULL_GAME, by years in the league.
    climb: float = 0.0

    @property
    def games_lost(self) -> float:
        """How many of his team's games left the absence is expected to cost him: what every value counts. More than
        games_out, since some absences run long."""
        return sum(1.0 - b for b in self.chance_back) if self.chance_back else self.games_out

    def absence(self) -> str:
        """The absence in words, to follow his name."""
        if self.chance_back and self.chance_back[-1] == 0:
            return "is out for the rest of the season"
        out, lost = round(self.games_out), round(self.games_lost)
        if not self.chance_back:
            return f"is expected to miss about {_games(lost, 'more ')}"
        if not out:
            return f"may miss more time (absences like his average {_games(lost, 'more ')})"
        return f"is likely out for about {_games(out, 'more ')}" + (f" (absences like his average {lost})" if lost > out else "")

    def to_dict(self) -> dict:
        return asdict(self)


def _decay(n_back: int, half_life: float) -> float:
    return 0.5 ** (n_back / half_life)


def opening_factors(n: float, rookie: bool = False, rookie_minutes: float = 1.0,
                    second_year_dip: float = 0.0) -> tuple[float, float]:
    """Minutes and per-minute output in a player's n-th game of the season (1 = his first), relative to
    his settled level. A rookie (no NBA minutes in the last two seasons) has his own dip on top, its
    minutes part scaled by ``rookie_minutes``; a second-year player, a minutes dip of ``second_year_dip``."""
    n = max(n, 1.0)
    e = math.exp(-(n - 1.0) / OPENING_GAMES)
    m, r = 1.0 - OPENING_DIP_MINUTES * e, 1.0 - OPENING_DIP_RATE * e
    if rookie:
        e = math.exp(-(n - 1.0) / ROOKIE_GAMES)
        m, r = m * (1.0 - ROOKIE_DIP_MINUTES * rookie_minutes * e), r * (1.0 - ROOKIE_DIP_RATE * e)
    if second_year_dip:
        m *= 1.0 - second_year_dip * math.exp(-(n - 1.0) / SECOND_YEAR_GAMES)
    return m, r


def opening_factor(n: float, rookie: bool = False, rookie_minutes: float = 1.0, second_year_dip: float = 0.0) -> float:
    """Fantasy output in a player's n-th game of the season relative to his settled level."""
    m, r = opening_factors(n, rookie, rookie_minutes, second_year_dip)
    return m * r


def climb_for(years: int | None) -> float:
    """The climb for a player in his ``years``-th NBA season: largest for a rookie, gone after CLIMB_YEARS seasons."""
    if years is None or years > CLIMB_YEARS:
        return 0.0
    return CLIMB_FIRST_YEAR * (CLIMB_YEARS + 1 - max(years, 1)) / CLIMB_YEARS


def _climb_ramp(n: float) -> float:
    return min(1.0, max(0.0, (n - CLIMB_START_GAME) / (CLIMB_FULL_GAME - CLIMB_START_GAME)))


def _climb_read(seen: int) -> float:
    """How far up the climb the update reads him after ``seen`` games. It weights recent games most, so the read
    trails the game he's on: minutes fade faster than output per minute, and the climb is about CLIMB_MINUTES_SHARE
    minutes."""
    if seen <= CLIMB_START_GAME:
        return 0.0

    def read(half_life: float) -> float:
        weights = [_decay(j, half_life) for j in range(seen)]
        return sum(w * _climb_ramp(seen - j) for j, w in enumerate(weights)) / sum(weights)

    return CLIMB_MINUTES_SHARE * read(MINUTES_HALF_LIFE_GAMES) + (1.0 - CLIMB_MINUTES_SHARE) * read(RATE_HALF_LIFE_GAMES)


# The share of his team's games a player will play from now on. Past seasons' games say less about it than they
# seem to: a healthy, regular player projected for 50% played 82% of the rest. So the preseason estimate is moved
# toward the average player's (AVAILABILITY_BASE), keeping AVAILABILITY_PRIOR_START of its distance from it before
# the season and AVAILABILITY_PRIOR_LATE once a few games are in, and then counts as AVAILABILITY_GAMES team games
# beside this season's. Fitted on 2023-24 to 2025-26 with each season held out in turn: the error in the share
# really played falls from 0.24 to 0.21 (scripts/backtest_availability.py).
AVAILABILITY_BASE = 0.73
AVAILABILITY_PRIOR_START = 0.5
AVAILABILITY_PRIOR_LATE = 0.1
AVAILABILITY_FADE_GAMES = 3.0
AVAILABILITY_GAMES = 90.0


def season_availability(preseason: float, played: float, team_games: int) -> float:
    """The chance a player plays a game from here on, from his preseason estimate and the games he has played of
    his team's so far this season."""
    team_games = max(team_games, played)  # more than his new team's, after a trade
    keep = AVAILABILITY_PRIOR_LATE + (AVAILABILITY_PRIOR_START - AVAILABILITY_PRIOR_LATE) * math.exp(
        -team_games / AVAILABILITY_FADE_GAMES)
    prior = AVAILABILITY_BASE + keep * (preseason - AVAILABILITY_BASE)
    return (AVAILABILITY_GAMES * prior + played) / (AVAILABILITY_GAMES + team_games)


def climb_factors(seen: int, availability: float, games: int, climb: float) -> list[float]:
    """His output in each of his team's next ``games`` games relative to his projection after ``seen`` games. The
    update has already read the climb in those games. He's expected to miss some of what's left, so his own game count
    rises by ``availability`` per team game. The app and scripts/backtest_recency.py both count this way: a count that
    used the games he really went on to play would know the future."""
    if not climb:
        return [1.0] * games
    base = 1.0 + climb * _climb_read(int(seen))
    return [(1.0 + climb * _climb_ramp(seen + availability * (k + 1))) / base for k in range(games)]


def return_factor(j, missed: float):
    """Minutes (and fantasy output) in a player's j-th game back (1 = his first) after missing ``missed`` straight
    team games, relative to his settled level. ``j`` can be an array of games."""
    if missed <= 0:
        return 1.0
    several = isinstance(j, np.ndarray)
    since = np.maximum(j, 1.0) if several else max(j, 1.0)
    faded = (np.exp if several else math.exp)(-(since - 1.0) * RETURN_MISSED_PER_GAME / missed)
    return 1.0 - RETURN_DIP * math.log1p(missed) * faded


def return_chances(status: str, games: int, missed: int, sure: int = 0) -> list[float]:
    """The chance a listed player is back by each of his team's next ``games`` games (BACK_LEVEL). ``missed``: his
    team's games he has missed in a row so far; ``sure``: the games before ESPN's return date, or that a note says he
    misses."""
    level, per_game, per_missed = BACK_LEVEL[status]
    x = level + per_missed * math.log1p(missed) + (BACK_DATED if sure else 0.0)
    one = BACK_ONE_GAME if missed == 1 and not sure and status != "DAY_TO_DAY" else 0.0
    after = (1.0 / (1.0 + math.exp(-(x + per_game * math.log(k) + one / k))) for k in range(1, games - sure + 1))
    return [0.0] * min(sure, games) + list(accumulate(after, max))  # once back he stays back


def _without(line: SeasonLine, games: list[GameLog]) -> SeasonLine:
    """A season line minus some of its games."""
    stats = dict(line.stats)
    for g in games:
        for k, v in g.stats.items():
            if k in stats:
                stats[k] = max(0.0, stats[k] - v)
    return line.model_copy(update={"gp": max(0.0, line.gp - len(games)), "stats": stats,
                                   "minutes": max(0.0, line.minutes - sum(g.minutes for g in games))})


_COUNTS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), start=1)}
_COUNTS |= {"a": 1, "another": 1, "couple": 2, "few": 3, "several": 4}
_N = r"\d{1,2}|" + "|".join(_COUNTS)
# A span of time: "4-6 weeks", "seven to 10 days", "two more weeks", "a couple of weeks", "several months".
_SPAN = re.compile(rf"\b({_N})(?:(?:[\s-]+(?:to|or)[\s-]+|\s?[-\u2013]\s?)({_N}))?[\s-]+(?:of\s+)?"
                   r"((?:more|additional|full)\s+)?(day|week|month)s?\b(?!-to-day)", re.I)
# Spans that aren't time still to come: "the last 3 weeks", "has been out for two weeks", "hasn't played in a month",
# "10-day contract", "3 weeks ago", "after a six-week absence".
_AHEAD = (r"will|'ll|would|could|may|might|should|is|remains|expected|likely|projected|scheduled|slated|set|ruled|shut"
          r"|next|another|given|faces?|takes?|timetable|timeline|recovery")
_LAST = re.compile(r"\b(?:(?:the|his|her|their|its)\s+last|past|previous|prior|first\s+\w+\s+in)\s+"
                   r"(?:(?:over|nearly|about|almost|roughly|more\s+than|at\s+least)\s+)?$", re.I)
_NOT_YET = rf"(?:(?!\b(?:{_AHEAD})\b)[^.;])*"  # the rest of a clause without a word that looks ahead
_GONE = re.compile(rf"\b(?:missed|missing|averag\w+|(?:been|was|were)\s+(?:out|sidelined|shelved|away|inactive)"
                   rf"|(?:been|was|were)\b{_NOT_YET}\bfor|(?:has|have|had)(?:n['\u2019]t|\s+not)\s+\w+)\b{_NOT_YET}$", re.I)
_OTHER = re.compile(r"^\W*(?:(?:contract|deal|ago|span|stretch|removed|out from)\b|post-?\s?(?:op|surg|injur))", re.I)
_ABSENCE = re.compile(r"^\W*(?:absence|layoff|hiatus)\b", re.I)
_BACK_FROM = re.compile(r"\b(?:after|following|from|since|end(?:s|ed|ing)?|snap\w*)\s+(?:(?:an?|the|his|over|nearly|almost)\s+)*$", re.I)
# "4-6 weeks after surgery" is a forecast when he'll miss them; "Friday, two weeks after his surgery" isn't.
_AFTER = re.compile(r"^\W*(?:after|since|following)\b", re.I)
_MISSES = re.compile(r"\b(?:miss|out|sidelin\w+|shelved|re-?(?:evaluat|examin|assess)\w*|return|absence|recovery|timetable"
                     r"|timeline)\b[^.;,]*$", re.I)
_YEAR = r"(?:\d{4}-\d{2} )?(?:season|campaign|year)\b"
_REST = rf"(?:remainder|rest) of (?:the |this )?{_YEAR}"
_OPENER = r"(?!['\u2019-]|\s+(?:open|debut))"  # "out for the season opener" is one game
_SEASON_ENDING = re.compile(rf"season[- ]ending|{_REST}|(?:out for|miss|sit out) the (?:entire |whole |full )?{_YEAR}{_OPENER}", re.I)
_DENIED = re.compile(r"(?:\b(?:not|no|never|status|avoid\w*|without|rather than|unlikely)\b|n['\u2019]t\b)"
                     r"(?:(?!\b(?:and|but|will)\b)[^.;,]){0,40}$", re.I)
# "He won't play again this season": the denial is the news.
_DONE = re.compile(r"\b(?:won['\u2019]t|will not|(?:not|\w+n['\u2019]t) (?:expected|likely) to|unlikely to) (?:play|return|suit up|appear|be back)"
                   rf"(?: (?:again|for|in|during|at all))* (?:this season\b|the {_REST}|the {_YEAR}{_OPENER})", re.I)
_DEAL = re.compile(r"\b(?:sign\w*|contract|guaranteed|deal|convert\w*|waive\w*)\b[^.;]*$", re.I)  # "signed for the rest of the season"
_LAST_YEAR = re.compile(r"^[^.;,]{0,40}\b(?:last\s+(?:season|year|spring|summer|fall|winter|january|february|march|april|may|june"
                        r"|july|august|september|october|november|december)|a year ago)\b", re.I)

# "He's stepping away from basketball", "announced his retirement". Not "is considering retirement", nor "is retiring
# after the season".
_QUITS = re.compile(r"\b(?:retir(?:ed|es|ing)\b(?! (?:from international|number|jersey))|announc\w+ (?:his|her|their) retirement\b"
                    r"|(?:step|walk)(?:s|ped|ed|ping|ing)? away from (?:basketball|the (?:game|nba|sport))\b)", re.I)
_NOT_YET_QUIT = re.compile(r"\b(?:consider|contemplat|mull|ponder|could|may|might|temporar|brief|international"
                           r"|(?:after|following|end of) (?:the|this|next) (?:season|year|playoffs))", re.I)


def _quits(note: str) -> bool:
    """Whether a note says a player has stopped playing altogether."""
    for sentence in re.split(r"[.;]\s", note):
        m = _QUITS.search(sentence)
        if m and not (_NOT_YET_QUIT.search(sentence) or _DENIED.search(sentence[: m.start()]) or _SPAN.search(sentence)):
            return True
    return False


def _still_ahead(note: str, m: re.Match) -> bool:
    """Whether a span in an injury note is time he's still to miss."""
    before, after = note[: m.start()], note[m.end():]
    if _LAST.search(before) or _OTHER.search(after) or _ABSENCE.search(after) and _BACK_FROM.search(before):
        return False
    if _AFTER.search(after):
        return bool(_MISSES.search(before))
    return bool(m.group(2) or m.group(3)) or not _GONE.search(before)  # a range or "more" is always a forecast


def games_from_injury_note(note: str | None, team_games_left: int, days_old: int = 0) -> tuple[float, str] | None:
    """How many more games an official injury note says a player will miss, or None when it doesn't say.
    ``days_old``: how long ago it was written, since "out two weeks" counts from then."""
    if not note:
        return None
    ending = _SEASON_ENDING.search(note)
    before, after = (note[: ending.start()], note[ending.end():]) if ending else ("", "")
    if _DONE.search(note) or ending and not (_DENIED.search(before) or _DEAL.search(before) or _LAST_YEAR.search(after)):
        return float(team_games_left), "note says season-ending"
    if _quits(note):
        return float(team_games_left), "note says he has stopped playing"
    m = next((m for m in _SPAN.finditer(note) if _still_ahead(note, m)), None)
    if not m:
        return None
    lo, hi = (int(x) if x.isdigit() else _COUNTS[x.lower()] for x in (m.group(1), m.group(2) or m.group(1)))
    if hi > 24 or lo > hi:
        return None
    days = (lo + hi) / 2 * {"day": 1, "week": 7, "month": 30}[m.group(4).lower()] - max(days_old, 0)
    if days <= 0:
        return None
    games = days * 82 / 174  # NBA teams play ~82 games in ~174 days
    return min(games, float(team_games_left)), f"note mentions '{m.group(0)}'"


class ProjectionEngine:
    def __init__(self, snapshot: LeagueSnapshot, model: ProjectionModel | None = None):
        self.s = snapshot
        self.model = model if model is not None else ProjectionModel.load()
        self.scoring: ScoringSettings = snapshot.settings.scoring
        if self.scoring.kind == "categories":
            # Category leagues still get an FP/G column (ESPN default weights) for sorting.
            self.fp_scoring = ScoringSettings()
        else:
            self.fp_scoring = self.scoring
        self.season = snapshot.settings.season
        lines = [h for p in snapshot.players.values() for h in p.history if h.season < self.season]
        self.lg = league_rates(lines)
        # A fantasy point here against one under ESPN's default scoring, from an average player's line.
        usual = split_rebounds(per_game_from_rates(self.lg[max(self.lg)] if self.lg else FALLBACK_LEAGUE_RATES, 30.0),
                                OREB_SHARE)
        self.fp_unit = max(self._fp(usual) / ScoringSettings().fantasy_points(usual), 1e-3)
        self.ensemble = (self.model.ensemble if self.model else {}) or {}
        self.prior_minutes = (self.model.prior_minutes if self.model else {}) or DEFAULT_PRIOR_MINUTES
        xfp = XfpModel.load()
        self.xfp_beta: dict[str, float] = xfp.rate_beta() if xfp else {}
        self._feats: dict[str, dict | None] = {}
        self._importance: dict[str, float] | None = None
        self._team_days: dict[str, list[int]] = {}  # each team's game days this season before today
        for d in sorted(snapshot.schedule.games):
            if d < snapshot.current_period:
                for t in snapshot.schedule.games[d]:
                    self._team_days.setdefault(t, []).append(d)

    # -- helpers -------------------------------------------------------------

    def _absences(self, p: Player, games: list[GameLog], gp: int) -> tuple[list[tuple[int, int]], int]:
        """For each of this season's logged games, (j, L): his j-th game back after missing L straight team games
        (L = 0: no absence since the season started). Plus the team games he has missed in a row up to now. A gap
        before his first logged game counts only when it is his first game of the season: ESPN's last 20 team
        games may start after older games of his."""
        out, prev, j, missed = [], 0, 0, 0
        for i, g in enumerate(games):
            days = self._team_days.get(g.team, [])
            gap = bisect_left(days, g.period) - bisect_right(days, prev)
            if i == 0 and gp > len(games):
                gap = 0
            if gap > 0:
                j, missed = 1, gap
            else:
                j += 1
            out.append((j, missed))
            prev = g.period
        team = self._team_days.get(p.pro_team, [])
        streak = len(team) - bisect_right(team, games[-1].period) if games else max(0, len(team) - gp)
        return out, streak

    def _prior_k(self, stat: str, weighted_minutes: float) -> float:
        """Prior strength in minutes; established players (more history) get a stronger prior."""
        k = self.prior_minutes.get(stat, 1000.0)
        if isinstance(k, dict):  # learned in training
            return (k["high"] if weighted_minutes >= k["split"] else k["low"]) * PRIOR_STRENGTH_SCALE
        return float(k)

    def _fp(self, per_game: dict[str, float]) -> float:
        if "REB" in per_game and "OREB" not in per_game:  # built from rates, which have rebounds in one number
            per_game = split_rebounds(dict(per_game), OREB_SHARE)
        return self.fp_scoring.fantasy_points(per_game)

    def _weights(self, target: str, available: list[str]) -> dict[str, float]:
        w = self.ensemble.get(target) or DEFAULT_ENSEMBLE
        sub = {k: w.get(k, 0.0) for k in available}
        tot = sum(sub.values())
        if tot <= 0:
            return {k: 1.0 / len(available) for k in available}
        return {k: v / tot for k, v in sub.items()}

    def _effective_weights(self, available: list[str]) -> dict[str, float]:
        """One weight per source for display: per-target blend weights averaged by each
        target's share of fantasy points (minutes scale every stat, so they count as the total)."""
        if self._importance is None:
            lg = self.lg[max(self.lg)] if self.lg else FALLBACK_LEAGUE_RATES
            base = self._fp(per_game_from_rates(lg, 30.0))
            imp = {}
            for k in RATE_STATS:
                bumped = dict(lg)
                bumped[k] = lg[k] * 1.01
                imp[k] = abs(self._fp(per_game_from_rates(bumped, 30.0)) - base)
            imp["mpg"] = sum(imp.values())
            self._importance = imp
        totals = {s: 0.0 for s in available}
        norm = 0.0
        for target, w_imp in self._importance.items():
            w = self._weights(target, available)
            for s_ in available:
                totals[s_] += w_imp * w.get(s_, 0.0)
            norm += w_imp
        return {k: v / norm for k, v in totals.items()} if norm else totals

    def _team_games_left(self, team: str, first: int) -> int:
        """His team's games from day ``first`` to the end of the fantasy season (the NBA's, when no matchups are set)."""
        last = max(remaining_days(self.s) or self.s.schedule.games, default=first)
        return self.s.schedule.team_games_between(team, first, last)

    # -- main ----------------------------------------------------------------

    def project_all(self) -> dict[str, PlayerProjection]:
        players = list(self.s.players.values())
        pre = self._preseason(players)
        # No team-minutes budget: teammates' recent games already carry an absence, and scaling healthy
        # players up toward 240 minutes overshot their real output by 7% (scripts/backtest_sims.py).
        out = {p.id: self._in_season(p, pre[p.id]) for p in players}
        overrides = {o.player_id: o for o in self.s.overrides}
        for p in players:
            self._finalize(p, out[p.id], overrides.get(p.id))
        return out

    def _preseason(self, players: list[Player]) -> dict[str, dict]:
        feats_rows, metas = [], []
        for p in players:
            hist = [h for h in p.history if h.season < self.season]
            espn = next((e for e in p.experts if e.season == self.season), None)
            years_pro = (self.season - p.debut_year) if p.debut_year else None
            feats, base = build_features(hist, self.season, p.age, years_pro, espn, p.adp, self.lg)
            feats_rows.append(feats)
            metas.append((p, base, espn))
        ml = self.model.predict(feats_rows) if self.model else {}
        result = {}
        for i, (p, base, espn) in enumerate(metas):
            src: dict[str, dict[str, float]] = {
                "sps": {"mpg": base.mpg, "avail": base.availability, **base.rates},
            }
            if espn and espn.minutes_per_game > 0:
                er = rates_from_per_game(espn.per_game, espn.minutes_per_game)
                src["espn"] = {"mpg": espn.minutes_per_game, "avail": min(1.0, espn.gp / 82), **er}
            if ml:
                src["ml"] = {
                    "mpg": float(np.clip(ml["mpg"][i], 3.0, 40.0)),
                    "avail": float(np.clip(ml["avail"][i], 0.05, 1.0)),
                    **{k: max(0.0, float(ml[k][i]) / 36) for k in RATE_STATS},
                }
            blended: dict[str, float] = {}
            for target in ["mpg", "avail"] + RATE_STATS:
                have = [s for s in src if target in src[s]]
                w = self._weights(target, have)
                blended[target] = sum(w[s] * src[s][target] for s in have)
            eff_w = self._effective_weights(list(src))
            sps_label = "Stat baseline (SPS)" if base.weighted_minutes > 0 else "League-rate prior (no recent player history)"
            sources = []
            for name, vals in src.items():
                pg = split_rebounds(per_game_from_rates({k: vals.get(k, base.rates[k]) for k in RATE_STATS},
                                                        vals["mpg"]), oreb_share(p.history))
                sources.append(SourceEstimate(
                    source={"sps": sps_label, "espn": "ESPN projection", "ml": "ML model"}[name],
                    weight=round(eff_w.get(name, 0.0), 3), mpg=vals["mpg"], availability=vals.get("avail"),
                    fp_pg=self._fp(pg), per_game=pg,
                ))
            result[p.id] = {"blend": blended, "sources": sources, "feats": feats_rows[i], "has_ml": bool(ml)}
        return result

    def _in_season(self, p: Player, pre: dict) -> PlayerProjection:
        blend = pre["blend"]
        prior_rates = {k: blend[k] for k in RATE_STATS}
        prior_mpg = blend["mpg"]

        # Today's games may still be on, and ESPN counts the minutes so far in both the game log and the
        # season totals, so a game at halftime would read as a quiet full game. They count from tomorrow.
        today = [g for g in p.recent_games if g.season == self.season and g.period >= self.s.current_period]
        done = [g for g in p.recent_games if g not in today]
        games = [g for g in done if g.season == self.season]
        carry = [g for g in done if g.season == self.season - 1][-CARRYOVER_GAMES:]
        cur = p.current if p.current and p.current.season == self.season else None
        if cur and today:
            cur = _without(cur, today)
        obs_tot = {k: 0.0 for k in RATE_STATS}
        obs_min = 0.0
        w_minutes_sum = 0.0
        mins_prior_w = 0.0
        seen = max(len(games), int(cur.gp) if cur else 0)
        back, games_missed = self._absences(p, games, seen)
        w_min = pre["feats"].get("w_min", 0.0)
        rookie = w_min == 0.0
        # Minutes last season and none the season before: a second-year player, mostly. His dip goes by his role,
        # and his settled level is above his preseason projection, a season average that includes the dip.
        second_year = not rookie and pre["feats"].get("l2_gp_frac") == 0.0
        # Without a known first season, the last two seasons still identify a rookie or second-year player; anyone
        # else counts as established.
        years = self.season - p.first_season + 1 if p.first_season else 1 if rookie else 2 if second_year else None
        dip_share = 1.0 if second_year else EARLY_DIP_BY_YEAR.get(years, 0.0)
        second_year_dip, level_mpg = 0.0, prior_mpg
        if dip_share:
            s = (SECOND_YEAR_NO_DIP_MPG - prior_mpg) / (SECOND_YEAR_NO_DIP_MPG - SECOND_YEAR_FULL_DIP_MPG)
            second_year_dip = SECOND_YEAR_DIP_MINUTES * dip_share * min(1.0, max(0.0, s))
            n_games = max(1, round(blend["avail"] * season_games(self.season)))
            level_mpg = prior_mpg / float(np.mean([1.0 - second_year_dip * math.exp(-n / SECOND_YEAR_GAMES)
                                                   for n in range(n_games)]))
        # His years in the league set his climb. A preseason projection is a season average that includes it, so
        # his level before any games is that average over the climb's average.
        climb = climb_for(years)
        if climb:
            level_mpg /= float(np.mean(climb_factors(0, blend["avail"], season_games(self.season), climb)))
        # Most recent game is index 0 in the decay. His first games of the season and first games back from an
        # absence count their minutes scaled up by their dips.
        for n_back, g in enumerate(reversed(games)):
            w = _decay(n_back, RATE_HALF_LIFE_GAMES)
            tot = line_rates_from_game(g.stats)
            for k in RATE_STATS:
                obs_tot[k] += w * tot.get(k, 0.0)
            obs_min += w * g.minutes
            wm = _decay(n_back, MINUTES_HALF_LIFE_GAMES)
            j, missed = back[len(games) - 1 - n_back]
            dip = opening_factors(seen - n_back, rookie, 1.0, second_year_dip)[0] * return_factor(j, missed)
            w_minutes_sum += wm * g.minutes / dip
            mins_prior_w += wm
        # Season-to-date beyond the logged games, as one older block: his first extra_gp games.
        if cur and cur.gp > len(games):
            extra_gp = cur.gp - len(games)
            extra_min = max(0.0, cur.minutes - sum(g.minutes for g in games))
            logged = {k: 0.0 for k in RATE_STATS}
            for g in games:
                for k, v in line_rates_from_game(g.stats).items():
                    logged[k] += v
            cur_tot = line_rates(cur)
            w = _decay(len(games) + extra_gp / 2, RATE_HALF_LIFE_GAMES)
            for k in RATE_STATS:
                obs_tot[k] += w * max(0.0, cur_tot.get(k, 0.0) - logged[k])
            obs_min += w * extra_min
            wm = _decay(len(games) + extra_gp / 2, MINUTES_HALF_LIFE_GAMES)
            f_min = float(np.mean([opening_factors(n, rookie, 1.0, second_year_dip)[0]
                                   for n in range(1, max(1, round(extra_gp)) + 1)]))
            w_minutes_sum += wm * extra_min / f_min
            mins_prior_w += wm * extra_gp
        # xFP: this season's shooting, passing, rebounding, steals and blocks move part of the way from what
        # happened toward what his opportunities were worth (fbb/xfp.py), by weights learned in
        # scripts/backtest_xfp.py. Attempts, minutes and everything else stay as they happened.
        season_min = obs_min
        xt = p.tracking if p.tracking and p.tracking.season == self.season and p.tracking.minutes > 0 else None
        if xt and season_min > 0:
            act, exp = line_rates_from_game(xt.actual), line_rates_from_game(xt.expected)
            for k, beta in self.xfp_beta.items():
                obs_tot[k] = max(0.0, obs_tot[k] + beta * (exp[k] - act[k]) / xt.minutes * season_min)
        # Last season's closing games continue the decay behind everything from this season, until he has
        # played SEASON_ONLY_AFTER_GAMES games this season.
        season_only = seen >= SEASON_ONLY_AFTER_GAMES and season_min > 0
        if season_only:
            carry = []
        for i, g in enumerate(reversed(carry)):
            w = CARRYOVER_RATE_WEIGHT * _decay(seen + i, RATE_HALF_LIFE_GAMES)
            for k, v in line_rates_from_game(g.stats).items():
                obs_tot[k] += w * v
            obs_min += w * g.minutes
            wm = CARRYOVER_MINUTES_WEIGHT * _decay(seen + i, MINUTES_HALF_LIFE_GAMES)
            w_minutes_sum += wm * g.minutes
            mins_prior_w += wm

        K = {k: 0.0 if season_only else self._prior_k(k, w_min) for k in RATE_STATS}
        rates = {k: (K[k] * prior_rates[k] + obs_tot[k]) / (K[k] + obs_min) for k in RATE_STATS}
        # Percentages from makes and attempts, with volume on its own: makes and misses catching up at different
        # speeds turned more attempts into a better percentage. Threes only without shot tracking, whose expected
        # makes already do this better.
        if not season_only:
            for made, missed, worth in (("FTM", "FTMI", FT_PRIOR_ATTEMPTS), ("3PM", "3PMI", THREE_PRIOR_ATTEMPTS)):
                before = prior_rates[made] + prior_rates[missed]
                if before <= 0 or (made == "3PM" and xt):
                    continue
                volume = (K[made] * before + obs_tot[made] + obs_tot[missed]) / (K[made] + obs_min)
                pct = ((worth * prior_rates[made] / before + obs_tot[made])
                       / (worth + obs_tot[made] + obs_tot[missed]))
                rates[made], rates[missed] = volume * pct, volume * (1 - pct)
        k_mpg = 0.0 if season_only else MINUTES_PRIOR_GAMES
        mpg = (k_mpg * level_mpg + w_minutes_sum) / (k_mpg + mins_prior_w)
        if years is None or years > CLIMB_YEARS:
            mpg *= LONG_VETERAN_MINUTES if years and years >= LONG_VETERAN_YEARS else VETERAN_MINUTES
        k_avg = float(np.mean([K[k] for k in ("FGM", "REB", "AST")]))
        in_season_weight = season_min / (obs_min + k_avg) if obs_min else 0.0
        carryover_weight = (obs_min - season_min) / (obs_min + k_avg) if obs_min else 0.0

        share = oreb_share(p.history + ([cur] if cur else []))
        per_game = split_rebounds(per_game_from_rates(rates, mpg), share)
        pre_pg = split_rebounds(per_game_from_rates(prior_rates, prior_mpg), share)
        season_fp = None
        if cur and cur.gp > 0:
            season_fp = self._fp({k: v / cur.gp for k, v in cur.stats.items()})
        # Last 10 games, reaching back into last season while this one is young.
        last10 = (carry + games)[-10:]
        recent_fp = float(np.mean([self._fp(g.stats) for g in last10])) if len(last10) >= 3 else None

        # Game-to-game volatility: shrink his observed SD toward the usual one at his level.
        fp = self._fp(per_game)
        fps = [self._fp(g.stats) for g in (games if season_only else done)[-30:]]
        prior_var = (GAME_SD_BASE * self.fp_unit + GAME_SD_SLOPE * max(fp, 0.0)) ** 2
        if len(fps) >= 5:
            n = len(fps)
            sd = math.sqrt((np.var(fps, ddof=1) * (n - 1) + prior_var * GAME_SD_GAMES) / (n - 1 + GAME_SD_GAMES))
        else:
            sd = math.sqrt(prior_var)

        self._feats[p.id] = pre["feats"] if pre["has_ml"] else None
        tracked_fp, xfp_fp = xfp_per_game(xt, self.fp_scoring, share) if xt and xt.gp else (None, None)
        back_games, back_from = back[-1] if back and not games_missed else (0, 0)
        # A rookie already playing his projected minutes has no minutes dip left to come; one playing as
        # far below them as the dip goes still has all of it.
        rookie_minutes = 0.0
        if rookie:
            rookie_minutes = 1.0
            played = cur.minutes / cur.gp if cur and cur.gp else None
            if played is None and games:
                played = float(np.mean([g.minutes for g in games]))
            if played is not None and ROOKIE_DIP_MINUTES > 0:
                shortfall = 1.0 - played / max(prior_mpg, 1.0)
                rookie_minutes = min(1.0, max(0.0, shortfall / ROOKIE_DIP_MINUTES))

        return PlayerProjection(
            player_id=p.id, name=p.name, pro_team=p.pro_team, positions=p.positions,
            mpg=mpg, availability=season_availability(blend["avail"], seen, len(self._team_days.get(p.pro_team, ()))),
            games_out=0.0, per_game=per_game,
            fp_pg=fp, fp_sd=sd, preseason_fp_pg=self._fp(pre_pg), season_fp_pg=season_fp,
            recent_fp_pg=recent_fp, games_played=int(cur.gp) if cur else 0,
            games_missed=games_missed, back_from=back_from, games_back=back_games if back_from else 0,
            sources=pre["sources"], in_season_weight=in_season_weight,
            carryover_games=len(carry) if CARRYOVER_RATE_WEIGHT or CARRYOVER_MINUTES_WEIGHT else 0,
            carryover_weight=carryover_weight, tracked_fp_pg=tracked_fp, xfp_pg=xfp_fp,
            flags=["rookie"] if rookie else ["second_year"] if second_year else [], rookie_minutes_dip=rookie_minutes,
            second_year_dip=second_year_dip, climb=climb,
        )

    def explain(self, pr: PlayerProjection) -> list[dict]:
        """SHAP attribution of the ML component, in fantasy points per game (computed on demand)."""
        feats = self._feats.get(pr.player_id)
        if feats is None or self.model is None:
            return []
        rates = {k: v / max(pr.mpg, 1e-6) for k, v in pr.per_game.items() if k in RATE_STATS}
        try:
            return self._explain_fp(self.model.contributions(feats), rates, pr.mpg)
        except Exception:  # noqa: BLE001 - explanations are best-effort
            return []

    def _explain_fp(self, contrib: dict[str, dict[str, float]], rates: dict[str, float], mpg: float) -> list[dict]:
        """Linearise SHAP contributions into fantasy points per game.

        FP/G = sum_s w_s * rate_s * mpg, so d(FP/G) ~= sum_s w_s * (mpg * d rate_s + rate_s * d mpg).
        Rate models are per-36, hence the /36.
        """
        groups: dict[str, float] = {}
        # Marginal FP per unit of each modelled per-minute rate, at the projected minutes.
        for stat in RATE_STATS:
            if stat not in contrib:
                continue
            bumped = dict(rates)
            bumped[stat] = rates[stat] + 1.0 / 36
            delta_fp = self._fp(per_game_from_rates(bumped, mpg)) - self._fp(per_game_from_rates(rates, mpg))
            for g, v in contrib[stat].items():
                groups[g] = groups.get(g, 0.0) + v * delta_fp
        if "mpg" in contrib:
            fp_per_min = self._fp(per_game_from_rates(rates, 1.0))
            for g, v in contrib["mpg"].items():
                groups[g] = groups.get(g, 0.0) + v * fp_per_min
        return sorted(({"factor": g, "fp_pg": round(v, 2)} for g, v in groups.items() if abs(v) >= 0.05),
                      key=lambda x: -abs(x["fp_pg"]))

    def _override_games(self, p: Player, override) -> float | None:
        """Games a league member said a player will miss, less those his team has played since. None without one,
        or once he's served them or played."""
        if override is None or override.out_games is None:
            return None
        return override_games_left(self.s, p, override.out_games, override.set_period, self.s.current_period)

    def _finalize(self, p: Player, pr: PlayerProjection, override) -> None:
        # New to his team, this season or since the last: a note only. Whether it widens the spread is untested.
        prev = next((g.team for g in reversed(p.recent_games[-NEW_TEAM_GAMES:]) if g.team not in ("", "FA", p.pro_team)),
                    None) if p.pro_team not in ("FA", "") else None
        if prev:
            pr.flags.append("new_team")
            pr.adjustments.append(Adjustment(
                kind="team_change", label=f"New team ({prev} → {p.pro_team})",
                detail="His role is less certain after a team change. The projection isn't adjusted for it: his games "
                       "with the new team update his minutes as they come.",
            ))
        # Not in the league any more: ESPN's pool keeps retired players on their last team.
        if not pr.games_played and p.first_season is not None and p.first_season < self.season - 1 and not any(
                h.gp for h in p.history if h.season >= self.season - INACTIVE_SEASONS) and not any(
                g.season >= self.season - INACTIVE_SEASONS for g in p.recent_games):
            pr.availability = 0.0
            pr.flags.append("inactive")

        if override is not None and override.minutes_pct:
            pct = max(-MANUAL_LIMIT, min(MANUAL_LIMIT, override.minutes_pct))
            pr.adjustments.append(Adjustment(
                kind="manual", label="League override",
                detail=(override.note or "Manual minutes adjustment") + f" ({pct:+.0%}, capped at ±15%).",
                minutes_pct=pct,
            ))

        total_pct = sum(a.minutes_pct for a in pr.adjustments)
        total_pct = max(MINUTES_ADJ_FLOOR, min(MINUTES_ADJ_CAP, total_pct))
        if total_pct:
            pr.mpg *= 1.0 + total_pct
            rates = {k: v / max(pr.per_game.get("MIN", 1.0), 1e-6) for k, v in pr.per_game.items()
                     if k in RATE_STATS}
            share = pr.per_game["OREB"] / pr.per_game["REB"] if pr.per_game.get("REB") else 0.0
            pr.per_game = split_rebounds(per_game_from_rates(rates, pr.mpg), share)
            pr.fp_sd *= 1.0 + total_pct

        # Injury: affects games played only. A player with minutes in today's game starts missing games with the next.
        status = (p.injury_status or "ACTIVE").upper()
        today = self.s.current_period
        in_todays_game = any(g.season == self.season and g.period == today for g in p.recent_games)
        first = today + in_todays_game
        games_left = self._team_games_left(p.pro_team, first)
        out_left = self._override_games(p, override)
        if out_left is not None:
            pr.games_out = min(out_left, float(games_left))
            pr.adjustments.append(Adjustment(kind="injury", label="League override: games out",
                                              detail=f"Set to {out_left:.0f} games by a league member.",
                                              games_out=pr.games_out))
        elif status in LISTED and not (in_todays_game and STATUS_GAMES.get(status, 1.0) < 1.0):  # that was about today
            detail = self._absence(p, pr, status, games_left, first)
            pr.adjustments.append(Adjustment(kind="injury", label=f"Injury: {status.replace('_', ' ').title()}",
                                              detail=detail, games_out=pr.games_lost))
        pr.fp_pg = self._fp(pr.per_game)


    def _absence(self, p: Player, pr: PlayerProjection, status: str, games_left: int, first: int) -> str:
        """Sets when a listed player is expected back (games_out, chance_back) and says why, for the app. ``first``: the
        day his ``games_left`` count from, after today when he's in today's game."""
        # A return date that takes in none of his team's games says nothing about a player who's still listed.
        back = p.expected_return
        ret_p = period_for_date(self.s.schedule, back) if back else None
        sure, said = 0, ""
        if ret_p is not None:
            sure = min(self.s.schedule.team_games_between(p.pro_team, first, ret_p - 1), games_left)
        if sure:
            when = f"{_games(sure)} from now" if sure < games_left else "after the season"
            said = f"ESPN's return date is {back:%b} {back.day}, {when}."
        if status in STATUS_GAMES:
            if status == "SUSPENSION" and ret_p is not None and ret_p >= self.s.current_period and not sure:
                pr.games_out = 0.0  # a suspension has a set end, and this one's is before his team plays again
                return f"Suspended until {back:%b} {back.day}, by his team's next game."
            pr.games_out = min(float(sure or STATUS_GAMES[status]), float(games_left))
            return said or f"ESPN status {status.title()}: about {STATUS_GAMES[status]:g} games missed."
        if status != "DAY_TO_DAY":
            today = as_of(self.s)
            days_old = (today - p.injury_note_date).days if today and p.injury_note_date else 0
            parsed = games_from_injury_note(p.injury_note, games_left, days_old)
            if parsed and int(parsed[0]) > sure:
                sure = int(parsed[0])
                said = f"The injury report's {parsed[1]}: about {_games(sure)}."
        missed = 0 if first > self.s.current_period else pr.games_missed
        pr.chance_back = return_chances(status, games_left, missed, sure)
        pr.games_out = float(sum(b < 0.5 for b in pr.chance_back))
        if not said:
            said = "Day to day." if status == "DAY_TO_DAY" else "Listed out, with no return date ahead."
            if missed:
                said += f" He has missed {_games(missed)} in a row."
        if sure >= games_left:
            return said
        soonest, fifth = pr.chance_back[sure], pr.chance_back[min(sure + 4, games_left - 1)]
        return (f"{said} Players listed like him come back gradually: he's {soonest:.0%} likely to be back for "
                f"{'the first game after that' if sure else 'the next game'} and {fifth:.0%} by the fifth.")


def _games(n: int, more: str = "") -> str:
    return f"{n} {more}game{'' if n == 1 else 's'}"


def override_games_left(snapshot: LeagueSnapshot, p: Player, out_games: int, since: int | None, today: int) -> float | None:
    """What's left on day ``today`` of the games a member said a player will miss, counted from day ``since``. None once
    his team has played that many, or he has played again. 0 says he isn't out."""
    if since is None:
        return float(out_games)
    if any(g.season == snapshot.settings.season and since <= g.period <= today for g in p.recent_games):
        return None
    if not out_games:
        return 0.0
    left = out_games - snapshot.schedule.team_games_between(p.pro_team, since, today - 1)
    return float(left) if left > 0 else None


def line_rates_from_game(stats: dict[str, float]) -> dict[str, float]:
    from .models import SeasonLine

    return line_rates(SeasonLine(season=0, stats=stats))


def as_of(snapshot: LeagueSnapshot) -> date | None:
    return snapshot.schedule.period_dates.get(snapshot.current_period)
