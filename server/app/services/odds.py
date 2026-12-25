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

# Refreshes come every 3 minutes during games, so the chart keeps about one reading every 10 minutes: a
# matchup's newest reading is replaced by the next one unless it came at least this long after the reading
# before it. Before, a reading was replaced by any newer one within 10 minutes, and a run of refreshes 3 to 7
# minutes apart kept only its last: a whole evening of games could leave one point. The newest reading before
# the day's first tip-off is never replaced by one after it: it's that day's "going in" odds.
KEEP_EVERY = timedelta(minutes=10)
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


def _replaceable(newest, before, today: int, tip: datetime | None, at: datetime) -> bool:
    """Whether a matchup's newest saved reading gives way to one taken at ``at`` (see KEEP_EVERY)."""
    t = _aware(newest.recorded_at)
    if newest.period != today or (tip is not None and t < tip <= at):
        return False  # an earlier day's last reading, or today's odds going into the games
    return t - _aware(before.recorded_at) < KEEP_EVERY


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
            # Plain columns, not rows: loaded rows would make the deletes below compare SQLite's zone-less
            # times with aware ones in Python.
            newest = db.execute(select(MatchupOdds.id, MatchupOdds.period, MatchupOdds.recorded_at).where(*same)
                                .order_by(MatchupOdds.recorded_at.desc(), MatchupOdds.id.desc()).limit(2)).all()
            if len(newest) == 2 and _replaceable(newest[0], newest[1], today, tip, at):
                db.execute(delete(MatchupOdds).where(MatchupOdds.id == newest[0].id))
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
    and after the previous game day's (``after_tip`` is the first saved during a day's games when none was
    saved before them). A finished week adds its result. ``scheduled`` is False when the two teams don't meet
    that week, and nothing is saved for such a pairing."""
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
        # None saved before the games: the first saved once they'd started, if any, so the page can tell
        # "Courtside wasn't open that day" from "it first refreshed after tip-off".
        after_tip = None if going_in is not None or tip is None else next(
            (p for at, p in points if p["period"] == d and at >= tip), None)
        dt = snap.schedule.period_dates.get(d)
        days.append({"period": d, "date": dt.isoformat() if dt else None, "odds": going_in, "after_tip": after_tip})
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
