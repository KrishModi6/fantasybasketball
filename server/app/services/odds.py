"""How a matchup's win odds moved through its week.

Courtside can't work out afterwards what its odds were on a past day: rosters, injuries and projections
have all moved on since. So every refresh saves the simulator's odds for each matchup of the current week
(and, on a week's last day, for next week's too), and the Matchups page reads them back as the odds going
into each day. Days the app didn't refresh stay blank.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from fbb.context import AnalysisContext
from fbb.matchup_sim import MatchupSimulator, week_results
from fbb.models import LeagueSnapshot
from fbb.xfp import EASTERN

from ..orm import League, MatchupOdds
from .analysis import get_analysis

# A newer refresh of the same matchup replaces one this recent (refreshes come every 3 minutes during games),
# unless the day's first game tipped off in between: that one is the day's "going in" odds.
REPLACE_WITHIN = timedelta(minutes=10)
KEEP = timedelta(days=400)
EVENING = time(19)  # when a day's first game is taken to tip off if the schedule doesn't say


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)  # SQLite drops the zone


def first_tip(snap: LeagueSnapshot, period: int) -> datetime | None:
    tips = snap.schedule.tipoffs.get(period)
    if tips:
        return _aware(tips[0])
    day = snap.schedule.period_dates.get(period)
    return datetime.combine(day, EVENING, EASTERN) if day else None


def _midnight(snap: LeagueSnapshot, period: int) -> datetime | None:
    day = snap.schedule.period_dates.get(period)
    return datetime.combine(day, time(0), EASTERN) if day else None


def _weeks_to_record(snap: LeagueSnapshot) -> list[int]:
    mp = snap.current_matchup_period
    out = [mp]
    days = snap.settings.matchup_periods.get(mp) or []
    # On a week's last day, next week's odds too: the preview before its first games is often only seen then.
    if days and snap.current_period >= max(days) and mp + 1 in snap.settings.matchup_periods:
        out.append(mp + 1)
    return out


def record_odds(db: Session, league: League) -> int:
    """Simulate every matchup of the current week as the page would (same seed and number of runs) and save
    the odds. Adds rows to the session without committing; returns how many."""
    a = get_analysis(db, league)
    if a is None:
        return 0
    ctx, snap = a.ctx, a.snapshot
    # In UTC: SQLite keeps a time's clock reading and drops its zone, and _aware reads it back as UTC.
    at = _aware(snap.fetched_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    season, today = snap.settings.season, snap.current_period
    tip = first_tip(snap, today)
    added = 0
    for mp in _weeks_to_record(snap):
        if not ctx.matchup_days(mp):
            continue
        live = mp == snap.current_matchup_period
        for m in snap.matchups:
            if m.matchup_period != mp or m.away_team_id is None:
                continue
            r = MatchupSimulator(ctx).simulate(m.home_team_id, m.away_team_id, mp)
            same = (MatchupOdds.league_id == league.id, MatchupOdds.season == season,
                    MatchupOdds.matchup_period == mp, MatchupOdds.home_id == m.home_team_id,
                    MatchupOdds.away_id == m.away_team_id)
            recent = db.scalars(select(MatchupOdds).where(*same, MatchupOdds.period == today,
                                                          MatchupOdds.recorded_at >= at - REPLACE_WITHIN)).all()
            stale = [o.id for o in recent if not (tip is not None and _aware(o.recorded_at) < tip <= at)]
            if stale:
                db.execute(delete(MatchupOdds).where(MatchupOdds.id.in_(stale)))
            db.add(MatchupOdds(
                league_id=league.id, season=season, matchup_period=mp, period=today,
                home_id=m.home_team_id, away_id=m.away_team_id,
                home_win=r["teams"][0]["win_prob"], tie=r["tie_prob"],
                home_score=m.home_score if live else 0.0, away_score=m.away_score if live else 0.0,
                recorded_at=at,
            ))
            added += 1
    db.execute(delete(MatchupOdds).where(MatchupOdds.league_id == league.id, MatchupOdds.recorded_at < at - KEEP))
    return added


def _point(o: MatchupOdds, flip: bool) -> dict:
    away_win = max(0.0, 1.0 - o.home_win - o.tie)
    a_win, b_win = (away_win, o.home_win) if flip else (o.home_win, away_win)
    a_score, b_score = (o.away_score, o.home_score) if flip else (o.home_score, o.away_score)
    return {"at": _aware(o.recorded_at).isoformat(), "period": o.period, "a_win": a_win, "b_win": b_win,
            "tie": o.tie, "a_score": a_score, "b_score": b_score}


def odds_history(db: Session, league_id: str, ctx: AnalysisContext, mp: int, team_a: int, team_b: int) -> dict:
    """The saved odds of ``team_a`` against ``team_b`` in matchup period ``mp``: every point (for the chart) and
    the odds going into each game day played so far, which are the last saved before that day's first tip-off
    and after the previous game day's. A finished week adds its result. ``scheduled`` is False when the two
    teams don't meet that week, and nothing is saved for such a pairing."""
    snap = ctx.s
    all_days = sorted(snap.settings.matchup_periods.get(mp) or [])
    start = _midnight(snap, all_days[0]) if all_days else None
    last = _midnight(snap, all_days[-1]) if all_days else None
    out = {"matchup_period": mp, "team_a": team_a, "team_b": team_b,
           "scoring": "points" if ctx.is_points else "categories", "scheduled": False,
           # The week runs from midnight (US Eastern) on its first day to midnight after its last, for the chart.
           "start": start.isoformat() if start else None,
           "end": (last + timedelta(days=1)).isoformat() if last else None,
           "points": [], "days": [], "result": None}
    pair = next((m for m in snap.matchups if m.matchup_period == mp and m.away_team_id is not None
                 and {m.home_team_id, m.away_team_id} == {team_a, team_b}), None)
    if pair is None or team_a == team_b:
        return out
    flip = pair.home_team_id != team_a
    rows = db.scalars(select(MatchupOdds).where(
        MatchupOdds.league_id == league_id, MatchupOdds.season == snap.settings.season,
        MatchupOdds.matchup_period == mp, MatchupOdds.home_id == pair.home_team_id,
        MatchupOdds.away_id == pair.away_team_id).order_by(MatchupOdds.recorded_at, MatchupOdds.id)).all()
    points = [(_aware(o.recorded_at), _point(o, flip)) for o in rows]
    game_days = [d for d in all_days if snap.schedule.games.get(d)] or list(all_days)
    days, since = [], None
    for d in game_days:
        if d > snap.current_period:
            break
        tip = first_tip(snap, d)
        going_in = None
        for at, p in points:
            if (since is None or at >= since) and (tip is None or at < tip):
                going_in = p
        dt = snap.schedule.period_dates.get(d)
        days.append({"period": d, "date": dt.isoformat() if dt else None, "odds": going_in})
        since = tip
    final = bool(all_days) and max(all_days) < snap.current_period
    if final:
        row = next((r for r in week_results(ctx, mp) if {r["home_id"], r["away_id"]} == {team_a, team_b}), None)
        if row:
            a_score, b_score = (row["away_score"], row["home_score"]) if flip else (row["home_score"], row["away_score"])
            winner = {"HOME": "B" if flip else "A", "AWAY": "A" if flip else "B"}.get(row["winner"], "TIE")
            out["result"] = {"a_score": a_score, "b_score": b_score, "winner": winner}
    out.update(scheduled=True, points=[p for _, p in points], days=days)
    return out
