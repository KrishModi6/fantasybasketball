"""Provider-neutral league data model.

Every connector (ESPN, Flaim, file import, demo) produces a ``LeagueSnapshot``.
The analytics engine only ever reads snapshots, so adding a data source never
touches the math.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat

from .constants import (
    DEFAULT_CATEGORIES,
    DEFAULT_POINTS_SCORING,
    DEFAULT_ROSTER_SLOTS,
    DERIVED_STATS,
)


class ScoringSettings(BaseModel):
    kind: Literal["points", "categories"] = "points"
    # Points leagues: stat key -> fantasy points per unit.
    points: dict[str, FiniteFloat] = Field(default_factory=lambda: dict(DEFAULT_POINTS_SCORING))
    # Category leagues: ordered list of category keys (e.g. "FG%", "3PM", "TO").
    categories: list[str] = Field(default_factory=lambda: list(DEFAULT_CATEGORIES))

    # How a week is decided: one win for the most points or categories, or a win, loss or tie for every category.
    each_category: bool = False
    # How many categories the league counts, with any Courtside doesn't know. 0: just the ones above.
    category_count: int = 0

    @property
    def results_per_week(self) -> int:
        """Wins, losses and ties a week adds to a team's record."""
        return max(self.category_count, len(self.categories), 1) if self.each_category else 1

    def fantasy_points(self, stats: dict[str, float]) -> float:
        total = 0.0
        for key, weight in self.points.items():
            if key in stats:
                total += weight * stats[key]
            elif key in DERIVED_STATS:
                total += weight * DERIVED_STATS[key](stats)
        return total

    def breakdown(self, stats: dict[str, float]) -> dict[str, float]:
        """Fantasy points contributed by each scoring stat."""
        out: dict[str, float] = {}
        for key, weight in self.points.items():
            value = stats.get(key)
            if value is None and key in DERIVED_STATS:
                value = DERIVED_STATS[key](stats)
            out[key] = weight * (value or 0.0)
        return out


class SeasonLine(BaseModel):
    """Totals for one player-season (or season-to-date)."""
    season: int
    team: str = ""
    gp: float = 0
    minutes: float = 0
    stats: dict[str, float] = Field(default_factory=dict)  # season totals


class GameLog(BaseModel):
    season: int
    period: int  # provider scoring period (one per calendar day)
    team: str = ""
    minutes: float = 0
    stats: dict[str, float] = Field(default_factory=dict)


class TrackingLine(BaseModel):
    """Season-to-date box score from NBA.com tracking: as it happened, and with the stats xFP prices
    replaced by what the player's opportunities were worth (fbb/xfp.py)."""
    season: int
    gp: float = 0
    minutes: float = 0
    actual: dict[str, float] = Field(default_factory=dict)
    expected: dict[str, float] = Field(default_factory=dict)


class ExpertProjection(BaseModel):
    """A published projection (ESPN, or uploaded from another site)."""
    source: str
    season: int
    gp: float
    minutes_per_game: float
    per_game: dict[str, float]


class Player(BaseModel):
    id: str
    name: str
    pro_team: str = "FA"
    positions: list[str] = Field(default_factory=list)
    eligible_slots: list[str] = Field(default_factory=list)
    injury_status: str = "ACTIVE"
    injury_note: str | None = None
    injury_note_date: date | None = None  # the day it was written
    expected_return: date | None = None
    age: float | None = None
    debut_year: int | None = None
    first_season: int | None = None  # his first NBA season, counted the way seasons are here (2026-27 is 2027)
    history: list[SeasonLine] = Field(default_factory=list)  # completed seasons
    current: SeasonLine | None = None  # season-to-date
    recent_games: list[GameLog] = Field(default_factory=list)
    tracking: TrackingLine | None = None  # season-to-date xFP inputs, when NBA.com was reachable
    experts: list[ExpertProjection] = Field(default_factory=list)
    ownership_pct: float | None = None
    adp: float | None = None
    fantasy_team_id: int | None = None  # None -> free agent
    on_waivers: bool = False
    waiver_clears: datetime | None = None  # when a claim on him processes (ESPN's waiverProcessDate)


class RosterEntry(BaseModel):
    player_id: str
    slot: str = "BE"


class FantasyTeam(BaseModel):
    id: int
    name: str
    abbrev: str = ""
    owner_name: str | None = None
    owner_ids: list[str] = Field(default_factory=list)  # ESPN member ids ("{GUID}"), the same as an owner's SWID
    roster: list[RosterEntry] = Field(default_factory=list)
    wins: int = 0
    losses: int = 0
    ties: int = 0
    points_for: float = 0
    points_against: float = 0
    adds_used: int | None = None  # pickups made in the current matchup, when the source says


class Matchup(BaseModel):
    matchup_period: int
    home_team_id: int
    away_team_id: int | None = None  # None -> bye
    home_score: float = 0
    away_score: float = 0
    winner: Literal["HOME", "AWAY", "TIE", "UNDECIDED"] = "UNDECIDED"
    is_playoff: bool = False
    # ESPN's playoffTierType: "WINNERS_BRACKET" for a championship-bracket game, a consolation ladder otherwise
    # ("NONE" in the regular season). None when the source doesn't say.
    playoff_tier: str | None = None
    # Category leagues: totals accrued so far this matchup (stat key -> value), when the source provides them.
    home_stats: dict[str, float] = Field(default_factory=dict)
    away_stats: dict[str, float] = Field(default_factory=dict)


class ProSchedule(BaseModel):
    """NBA schedule indexed by scoring period (one period per calendar day)."""
    season: int
    period_dates: dict[int, date] = Field(default_factory=dict)
    games: dict[int, list[str]] = Field(default_factory=dict)  # period -> teams playing
    tipoffs: dict[int, tuple[datetime, datetime]] = Field(default_factory=dict)  # period -> first and last tip-off
    team_tips: dict[int, dict[str, datetime]] = Field(default_factory=dict)  # period -> team -> its tip-off

    def team_games_between(self, team: str, start: int, end: int) -> int:
        return sum(1 for p in range(start, end + 1) if team in self.games.get(p, ()))


class LeagueSettings(BaseModel):
    name: str
    season: int
    scoring: ScoringSettings = Field(default_factory=ScoringSettings)
    roster_slots: dict[str, int] = Field(default_factory=lambda: dict(DEFAULT_ROSTER_SLOTS))
    team_count: int = 10
    regular_season_matchups: int = 19
    playoff_teams: int = 4
    playoff_round_weeks: list[int] = Field(default_factory=lambda: [2, 2])
    # matchup period -> scoring periods (days) it spans
    matchup_periods: dict[int, list[int]] = Field(default_factory=dict)
    acquisition_limit_per_matchup: int | None = 7
    waiver_hours: int = 48  # how long a dropped player stays on waivers
    trade_deadline: datetime | None = None
    lineup_lock: Literal["daily", "weekly"] = "daily"
    playoff_seeding_tiebreaker: str = "H2H_RECORD"
    unsupported: list[str] = Field(default_factory=list)  # what the league uses that Courtside can't model, in words


class NewsItem(BaseModel):
    id: str
    headline: str
    description: str = ""
    published: datetime | None = None
    player_ids: list[str] = Field(default_factory=list)
    source: str = "ESPN"
    link: str | None = None


class PlayerOverride(BaseModel):
    """A bounded, manual adjustment entered by a league member (e.g. a role change)."""
    player_id: str
    minutes_pct: float = 0.0  # clamped to +/-15%
    out_games: int | None = None  # override expected games missed
    set_period: int | None = None  # the day it was set, so the games missed since count toward out_games
    note: str = ""


class LeagueSnapshot(BaseModel):
    settings: LeagueSettings
    teams: list[FantasyTeam]
    players: dict[str, Player]
    matchups: list[Matchup] = Field(default_factory=list)
    schedule: ProSchedule
    current_period: int = 1  # today's scoring period
    current_matchup_period: int = 1
    news: list[NewsItem] = Field(default_factory=list)
    overrides: list[PlayerOverride] = Field(default_factory=list)
    source: str = "manual"
    fetched_at: datetime | None = None
    warnings: list[str] = Field(default_factory=list)
    data_version: int = 0  # what the sync that built it collected (app.services.sync.DATA_VERSION)

    def team(self, team_id: int) -> FantasyTeam:
        for t in self.teams:
            if t.id == team_id:
                return t
        raise KeyError(f"team {team_id} not in league")

    def roster_ids(self, team_id: int) -> list[str]:
        return [e.player_id for e in self.team(team_id).roster if e.player_id in self.players]

    def free_agents(self) -> list[Player]:
        rostered = {e.player_id for t in self.teams for e in t.roster}
        return [p for pid, p in self.players.items() if pid not in rostered]
