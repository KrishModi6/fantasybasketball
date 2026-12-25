"""Two made-up leagues with a bit of everything, and what the app says about them.

Most tests check one rule. This one notices when a number moves that no rule named: the readings below are compared
with the ones saved in tests/golden/. When a change was meant to move them, read what moved, then save the new ones:

    GOLDEN=save python -m pytest tests/test_golden.py          (PowerShell: $env:GOLDEN = "save"; python -m pytest ...)

A new version of numpy can deal other random numbers. If only simulated odds moved after an upgrade, that's why.
"""

from __future__ import annotations

import json
import os
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from factories import NBA, make_snapshot
from fbb.context import AnalysisContext
from fbb.improve import lineup_plan, streaming_moves, team_report
from fbb.matchup_sim import MatchupSimulator
from fbb.models import ExpertProjection, GameLog, LeagueSnapshot, ScoringSettings, SeasonLine, TrackingLine
from fbb.projections import ProjectionEngine
from fbb.rosters import season_windows
from fbb.schedule import build_matchup_periods
from fbb.strength import MatchupModel, league_strength, team_windows
from fbb.trades import TradeEvaluator, find_offers, find_three_team_trades, find_trades
from fbb.valuation import player_values

SAVED = Path(__file__).parent / "golden"
CATEGORIES = ["FG%", "FT%", "3PM", "REB", "AST", "STL", "BLK", "TO", "PTS", "TECH"]  # the last isn't one Courtside projects
WEEK, TODAY = 10, 66  # the Wednesday of week 10 of 12: weeks 12 and on are late enough in a season to swing more

# Status, team games missed so far, days until the return ESPN lists. Team 1 has players 1 to 8, team 2 the next 8.
HURT = {"2": ("OUT", 6, 12), "6": ("OUT", 2, None), "11": ("DAY_TO_DAY", 1, None), "19": ("OUT", 1, None),
        "28": ("INJURY_RESERVE", 9, None), "31": ("OUT", 4, 3), "40": ("OUT", 14, 40), "45": ("OUT", 3, 5)}
BACK = "34"  # missed eight games and has played two since
TRADED = "13"  # to his NBA team, a month ago
WEAK = {"8": 0.35, "37": 0.45, "40": 0.5}  # worse than what's on waivers
YOUNG = {"7": 2027, "15": 2026, "22": 2025}  # the first season of a rookie, a second-year and a third-year player
TRACKED = ("1", "9")  # NBA.com says what their shots were worth
TIPS = {"EEE": -4, "AAA": -1, "CCC": 1}  # tonight's games by hours from now: over, on, and still to come

TRADES = [  # what each team sends to whom
    {1: {"1": 2}, 2: {"9": 1}},
    {1: {"2": 4}, 4: {"26": 1}},  # who's in the IR slot
    {1: {"3": 5, "4": 5}, 5: {"33": 1}},
    {3: {"17": 4}, 4: {"28": 3, "31": 3}},  # two hurt players for a healthy one
    {1: {"8": 2}, 2: {"10": 1}},
    {2: {"12": 4}, 4: {"28": 2}},  # somebody goes when he's back
    {1: {"5": 3}, 3: {"18": 5}, 5: {"35": 1}},
    {3: {"17": 1}, 1: {}},  # for nothing
]
DONE = {2: {"1": 1}, 1: {"9": 2}}  # a trade that already went through


def busy_league(categories: bool) -> LeagueSnapshot:
    """Mid-season, mid-week, during a night's games: five teams (so byes), players hurt, just back, traded, on waivers and
    new to the league, two full IR slots, an open spot, a team with no pickups left, and players nobody needs."""
    rng = random.Random(41)
    snap = make_snapshot(n_teams=5, roster=8, seed=5)
    s = snap.settings
    s.playoff_teams, s.playoff_round_weeks = 4, [2, 2]
    s.matchup_periods = build_matchup_periods(snap.schedule, s.regular_season_matchups, s.playoff_round_weeks)
    s.acquisition_limit_per_matchup = 4
    if categories:
        s.scoring, s.roster_slots["IR"] = ScoringSettings(kind="categories", categories=CATEGORIES), 2
    else:
        s.scoring.points |= {"DD": 4.0, "TD": 8.0}
    snap.current_matchup_period, snap.current_period = WEEK, TODAY
    snap.fetched_at = datetime(2026, 12, 24, 1, 0, tzinfo=timezone.utc)
    snap.schedule.team_tips[TODAY] = {team: snap.fetched_at + timedelta(hours=h) for team, h in TIPS.items()}
    for p in snap.players.values():
        _play_season(snap, p, rng)
    for pid, (status, _, back) in HURT.items():
        p = snap.players[pid]
        p.injury_status = status
        p.expected_return = date(2026, 12, 23) + timedelta(days=back) if back else None
    snap.team(1).roster[1].slot = snap.team(5).roster[7].slot = "IR"
    for e, slot in zip(snap.team(2).roster, ("G", "F", "BE", "C", "UT", "UT", "BE", "BE")):
        e.slot = slot  # the only team whose lineup the source gives
    snap.team(3).roster = [e for e in snap.team(3).roster if e.player_id != "24"]
    snap.players["24"].fantasy_team_id = None
    snap.players["43"].on_waivers, snap.players["43"].waiver_clears = True, snap.fetched_at + timedelta(days=2)
    _play_matchups(snap, rng, categories)
    snap.team(1).adds_used, snap.team(4).adds_used = 1, 4
    return snap


def _play_season(snap: LeagueSnapshot, p, rng: random.Random) -> None:
    """His games so far: his usual line at this season's level, a little more or less each night."""
    usual, level = p.history[-1], rng.uniform(0.85, 1.2) * WEAK.get(p.id, 1.0)
    for line in p.history:
        line.stats = {k: v * WEAK.get(p.id, 1.0) for k, v in line.stats.items()}
    days = [d for d in range(1, TODAY) if p.pro_team in snap.schedule.games[d]]
    missed = HURT.get(p.id, ("", 0, None))[1]
    played = [d for d in (days[:-missed] if missed else days) if rng.random() < 0.92]
    if p.id == BACK:
        played = [d for d in days[:-10]] + days[-2:]
    for d in played:
        minutes = usual.minutes / usual.gp * rng.uniform(0.8, 1.2)
        g = {k: round(v / usual.minutes * minutes * level * rng.uniform(0.5, 1.5)) for k, v in usual.stats.items()}
        g["3PM"], g["DD"], g["TD"] = min(g["3PM"], g["FGM"]), float(g["PTS"] > 9 < g["REB"]), 0.0
        g["FGA"], g["FTA"], g["3PA"] = (max(g[a], g[m]) for a, m in (("FGA", "FGM"), ("FTA", "FTM"), ("3PA", "3PM")))
        g["PTS"] = 2 * g["FGM"] + g["3PM"] + g["FTM"]
        team = NBA[(NBA.index(p.pro_team) + 1) % len(NBA)] if p.id == TRADED and d < 36 else p.pro_team
        p.recent_games.append(GameLog(season=2027, period=d, team=team, minutes=minutes, stats=g))
    done = p.recent_games
    p.current = SeasonLine(season=2027, team=p.pro_team, gp=len(done), minutes=sum(g.minutes for g in done),
                           stats={k: sum(g.stats[k] for g in done) for k in usual.stats})
    if p.id in TRACKED:
        p.tracking = TrackingLine(season=2027, gp=p.current.gp, minutes=p.current.minutes, actual=p.current.stats,
                                  expected={k: v * (0.9 if k in ("FGM", "3PM", "PTS") else 1.1) for k, v in p.current.stats.items()})
    if p.id in YOUNG:
        p.first_season = YOUNG[p.id]
        p.history = [line for line in p.history if line.season >= p.first_season]
        p.experts = [ExpertProjection(source="ESPN", season=2027, gp=70, minutes_per_game=usual.minutes / usual.gp,
                                      per_game={k: v / usual.gp for k, v in usual.stats.items()})]
    if p.id not in HURT and TIPS.get(p.pro_team, 1) < 0:  # tonight's box score so far
        share = 1.0 if TIPS[p.pro_team] < -2 else 0.4
        p.recent_games = done + [GameLog(season=2027, period=TODAY, team=p.pro_team, minutes=share * usual.minutes / usual.gp,
                                         stats={k: round(share * v / usual.gp) for k, v in usual.stats.items()})]


def _play_matchups(snap: LeagueSnapshot, rng: random.Random, categories: bool) -> None:
    teams = {t.id: t for t in snap.teams}
    for m in snap.matchups:
        home, away = teams[m.home_team_id], teams.get(m.away_team_id)
        if away is None or m.matchup_period > WEEK:
            continue
        m.home_score = rng.randint(2, 7) if categories else round(rng.uniform(620, 900), 1)
        m.away_score = 9 - m.home_score if categories else round(rng.uniform(620, 900), 1)
        if m.matchup_period == WEEK:  # two days in
            if categories:
                m.home_stats, m.away_stats = ({"PTS": 150, "REB": 60, "AST": 35, "STL": 8, "BLK": 5, "TO": 17 + k, "FGM": 55, "FGA": 118,
                                               "FTM": 28 - k, "FTA": 35, "3PM": 12 + k, "3PA": 36} for k in (0, 3))
            m.home_score, m.away_score = (0, 0) if categories else (212.0, 188.5)
            continue
        if m.matchup_period == 4 and not categories:
            m.away_score = m.home_score
        if m.home_score == m.away_score:
            m.winner = "TIE"
            home.ties, away.ties = home.ties + 1, away.ties + 1
        else:
            m.winner = "HOME" if m.home_score > m.away_score else "AWAY"
            first, second = (home, away) if m.winner == "HOME" else (away, home)
            first.wins, second.losses = first.wins + 1, second.losses + 1
        for t, own, other in ((home, m.home_score, m.away_score), (away, m.away_score, m.home_score)):
            t.points_for, t.points_against = t.points_for + own, t.points_against + other


SIDE = ("grade", "p_gain", "delta_ros", "delta_pct", "delta_per_week", "range_low_per_week", "range_high_per_week",
        "delta_this_week", "delta_near_per_week", "delta_playoffs", "delta_vs_roster_per_week", "before_win", "after_win",
        "before_playoff_odds", "after_playoff_odds", "before_title_odds", "after_title_odds", "seen_delta_pct", "auto_drops",
        "auto_adds", "return_drops", "counted_as_pickups", "advantages", "disadvantages", "risks")


def readings(snap: LeagueSnapshot) -> dict:
    """What the pages show, league by league."""
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    as_is = team_windows(ctx)
    season = season_windows(ctx, as_is)
    ids, weeks = [t.id for t in snap.teams], ctx.remaining_mps()
    out: dict = {"players": {p: [ctx.proj[p].fp_pg, ctx.proj[p].fp_sd, ctx.proj[p].availability, ctx.proj[p].games_out,
                                 ctx.proj[p].games_lost, v["value_pg"], v["ros_value"], v["vorp"]]
                             for p, v in player_values(ctx).items()}}
    out["teams"] = {t: [as_is[t].mean, as_is[t].var, season[t].mean, season[t].var] for t in ids}
    out["rankings"] = [{"team": r.team_id, "scores": [r.power_score, r.ros_score, r.season_pct, r.recent_form, r.ppw],
                        "odds": [r.proj_wins, r.playoff_odds, r.title_odds, r.avg_seed],
                        "why": [r.explanation.get("strengths"), r.explanation.get("weaknesses")]}
                       for r in league_strength(ctx, season)]
    quick = MatchupModel(ctx, season)
    out["quick odds"] = {f"{a} v {b}, week {mp}": quick.p_win(a, b, mp) for a in ids for b in ids if a < b for mp in weeks}
    out["simulated"] = {}
    for a, b, mp in ((1, 2, weeks[0]), (3, 4, weeks[0]), (1, 4, weeks[1]), (5, 1, weeks[-1])):
        r = MatchupSimulator(ctx).simulate(a, b, mp, n=2000)
        out["simulated"][f"{a} v {b}, week {mp}"] = {
            "tie": r["tie_prob"], "settled": r["precision"]["converged"], "decide": [p["player_id"] for p in r["key_players"][:3]],
            "teams": [[t["win_prob"], t["mean"], t["sd"], t["p10"], t["p90"], t["starts"]] for t in r["teams"]],
            "players": [[p["player_id"], p["starts"], p["mean"], p["pickup"]] for t in r["teams"] for p in t["players"]],
            "categories": [[c["category"], c["a_win"], c["tie"], c["decides"]] for c in r.get("categories", {}).get("rows", [])]}
    ev = TradeEvaluator(ctx, season)
    out["trades"] = []
    for sends in TRADES:
        r = ev.evaluate_multi(sends)
        out["trades"].append([{k: s[k] for k in SIDE} | {"categories": [[c["category"], c["before"], c["after"], c["change"]]
                                                                              for c in s["categories"]]} for s in r["sides"]])
    out["done"] = [{k: s[k] for k in SIDE} for s in ev.evaluate_completed(DONE)["sides"]]
    loose = {"min_partner_pct": -0.03}  # few trades suit both teams in a league this small
    out["offers"] = [find_offers(ctx, 1, [p], ev, limit=4, **loose) for p in ("29", "33")]
    out["ideas"] = [find_trades(ctx, 4, ev, limit=5, **loose), find_three_team_trades(ctx, 4, ev, limit=3, **loose)]
    out["advice"] = {t: team_report(ctx, t, as_is, season) for t in ids}
    out["next week"] = {t: streaming_moves(ctx, t, mp=weeks[1]) for t in ids}
    out["lineups"] = {t: lineup_plan(ctx, t, n_days=3) for t in (1, 2)}
    return json.loads(json.dumps(out, default=str))


def _moved(was, now, at: str = "") -> list[str]:
    """Every place the two differ by more than rounding."""
    if isinstance(was, dict) and isinstance(now, dict):
        return [x for k in {**was, **now} for x in _moved(was.get(k), now.get(k), f"{at} / {k}")]
    if isinstance(was, list) and isinstance(now, list) and len(was) == len(now):
        return [x for i, (a, b) in enumerate(zip(was, now)) for x in _moved(a, b, f"{at}[{i}]")]
    numbers = all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (was, now))
    same = now == pytest.approx(was, rel=2e-3, abs=2e-3) if numbers else was == now
    return [] if same else [f"{at.lstrip(' /')}: {was} -> {now}"]


def _rounded(x):
    if isinstance(x, float):
        return float(f"{x:.5g}")
    if isinstance(x, dict):
        return {k: _rounded(v) for k, v in x.items()}
    return [_rounded(v) for v in x] if isinstance(x, list) else x


@pytest.mark.parametrize("kind", ["points", "categories"])
def test_nothing_moved_that_wasnt_meant_to(kind):
    path, now = SAVED / f"{kind}.json", _rounded(readings(busy_league(kind == "categories")))
    if os.environ.get("GOLDEN") == "save":
        lines = [f" {json.dumps(k)}: {json.dumps(v, separators=(',', ':'))}" for k, v in now.items()]
        path.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")
    moved = _moved(json.loads(path.read_text(encoding="utf-8")), now)
    assert not moved, f"{len(moved)} readings moved (see the top of this file):\n" + "\n".join(moved[:40])
