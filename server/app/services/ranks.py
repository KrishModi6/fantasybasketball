"""Who moved in the power rankings.

A past day's ranking can't be worked out afterwards (rosters, injuries and projections have moved on), so the first
refresh of each scoring day saves it, and the Rankings page compares today's with the one from a week before.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from fbb.models import LeagueSnapshot
from fbb.strength import RANKING_METHOD

from ..orm import League, PowerRank
from .analysis import get_analysis

COMPARE_DAYS = 7


def _saved(league_id: str, snap: LeagueSnapshot):
    return (PowerRank.league_id == league_id, PowerRank.season == snap.settings.season,
            PowerRank.method == RANKING_METHOD)


def record_ranks(db: Session, league: League) -> int:
    """Save today's rankings unless they already are. Adds rows without committing; returns how many."""
    a = get_analysis(db, league)
    if a is None:
        return 0
    today = a.snapshot.current_period
    if db.scalar(select(PowerRank.id).where(*_saved(league.id, a.snapshot), PowerRank.period == today).limit(1)):
        return 0
    rows = [PowerRank(league_id=league.id, season=a.snapshot.settings.season, period=today, team_id=t.team_id,
                      method=RANKING_METHOD, rank=t.rank, ros_rank=t.ros_rank, power_score=t.power_score)
            for t in a.strength()]
    db.add_all(rows)
    return len(rows)


def rank_changes(db: Session, league_id: str, snap: LeagueSnapshot) -> dict[int, dict]:
    """Each team's rank a week ago: the last saved ranking at least COMPARE_DAYS days old, or the oldest one while
    there's less history than that. ``days_ago`` says which. Empty until a day before today has been saved."""
    where = _saved(league_id, snap)
    period = db.scalar(select(func.max(PowerRank.period)).where(
        *where, PowerRank.period <= snap.current_period - COMPARE_DAYS))
    if period is None:
        period = db.scalar(select(func.min(PowerRank.period)).where(*where, PowerRank.period < snap.current_period))
    if period is None:
        return {}
    return {r.team_id: {"rank": r.rank, "ros_rank": r.ros_rank, "power_score": r.power_score,
                        "days_ago": snap.current_period - period}
            for r in db.scalars(select(PowerRank).where(*where, PowerRank.period == period))}
