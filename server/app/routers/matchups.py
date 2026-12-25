"""Weekly matchups and the Monte Carlo matchup simulator."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from fbb.improve import streaming_moves
from fbb.matchup_sim import DEFAULT_SIMS, MatchupSimulator, finished_weeks, week_options, week_results
from fbb.strength import MatchupModel

from ..db import get_db
from ..schemas import SimulateIn
from ..services.analysis import LeagueAnalysis
from ..services.odds import odds_history
from .analysis import analysis

router = APIRouter(prefix="/api/leagues/{league_id}/matchups", tags=["matchups"])


@router.get("")
def matchups(a: LeagueAnalysis = Depends(analysis), matchup_period: int | None = Query(None, ge=1)):
    """A week's scheduled matchups with quick (Normal-approximation) projections, or for a week already played,
    its final scores (``final`` and ``results``). Opens on the current week, or the last one once the season
    is over."""
    ctx = a.ctx
    upcoming, past = week_options(ctx), finished_weeks(ctx)
    weeks = past + upcoming
    scoring = "points" if ctx.is_points else "categories"
    if not weeks:
        return {"weeks": [], "matchup_period": None, "matchups": [], "final": False, "results": []}
    valid = {w["matchup_period"] for w in weeks}
    mp = matchup_period if matchup_period in valid else (upcoming[0] if upcoming else past[-1])["matchup_period"]
    if any(w["matchup_period"] == mp for w in past):
        return {"weeks": weeks, "matchup_period": mp, "matchups": [], "final": True,
                "results": week_results(ctx, mp), "scoring": scoring}
    mm = MatchupModel(ctx, a.season)
    rows = []
    for m in ctx.s.matchups:
        if m.matchup_period != mp or m.away_team_id is None:
            continue
        hm, hv = mm.dist(m.home_team_id, mp)
        am, av = mm.dist(m.away_team_id, mp)
        hc, ac = (None, None) if ctx.is_points else mm.categories_won(m.home_team_id, m.away_team_id, mp)
        rows.append({
            "home_id": m.home_team_id, "away_id": m.away_team_id,
            "home_name": ctx.s.team(m.home_team_id).name, "away_name": ctx.s.team(m.away_team_id).name,
            "home_proj": hm, "away_proj": am, "home_sd": hv ** 0.5, "away_sd": av ** 0.5,
            "home_cats": hc, "away_cats": ac,
            "home_score": m.home_score, "away_score": m.away_score,
            "home_win_prob": mm.matchup_odds(m.home_team_id, m.away_team_id, mp),
        })
    return {"weeks": weeks, "matchup_period": mp, "matchups": rows, "final": False, "results": [],
            "scoring": scoring}


@router.get("/odds")
def odds(team_a: int = Query(...), team_b: int = Query(...), matchup_period: int = Query(..., ge=1),
         a: LeagueAnalysis = Depends(analysis), db: Session = Depends(get_db)):
    """How the win odds of a week's matchup moved, from the odds saved at each refresh (services/odds.py)."""
    teams = {t.id for t in a.snapshot.teams}
    if team_a not in teams or team_b not in teams:
        raise HTTPException(404, "Team not found")
    return odds_history(db, a.league_id, a.ctx, matchup_period, team_a, team_b)


@router.post("/simulate")
async def simulate(body: SimulateIn, a: LeagueAnalysis = Depends(analysis)):
    teams = {t.id for t in a.snapshot.teams}
    if body.team_a not in teams or body.team_b not in teams:
        raise HTTPException(404, "Team not found")

    def run():
        # Fixed seed per request: the same question gives the same answer, so toggling a player is a clean comparison.
        sits = set(body.exclude)
        result = MatchupSimulator(a.ctx, seed=body.seed).simulate(
            body.team_a, body.team_b, body.matchup_period, sits, body.sims)
        # The pickups that would raise each team's chance of winning this matchup the most.
        for team, rival in zip(result["teams"], (body.team_b, body.team_a)):
            team["opportunities"] = streaming_moves(a.ctx, team["team_id"], limit=3, mp=body.matchup_period, opponent=rival,
                                                    plan=False, sits=sits)["moves"]
        return result

    try:
        return await run_in_threadpool(run)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


__all__ = ["router", "DEFAULT_SIMS"]
