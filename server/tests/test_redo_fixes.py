"""Regression tests for what turned up when 7.4.0's checks were run again (7.4.1): other kinds of league, the last weeks
of a season, category trades, and requests nobody should send."""

from __future__ import annotations

import json
import random
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.orm import Activity, League
from app.security import encrypt_json
from app.services import sync
from app.services.present import team_detail
from factories import make_snapshot
from fbb.connectors import demo
from fbb.connectors.base import ConnectorError
from fbb.connectors.fileimport import FileConnector, parse_upload
from fbb.improve import add_drop_moves, diagnose
from fbb.matchup_sim import categories_won, week_results
from fbb.models import GameLog, Matchup, ScoringSettings, TrackingLine
from fbb.projections import ProjectionEngine
from fbb.rosters import season_windows
from fbb.schedule import build_matchup_periods
from fbb.strength import MatchupModel, league_strength, remaining_schedule, simulate_season, team_windows
from fbb.trades import TradeEvaluator
from test_engine import _pro_teammates
from test_review_fixes import _bracket_game, _ctx, _league, _playoff_league, _quiet_sync, _start_week, _user, client  # noqa: F401

NINE = ["FG%", "FT%", "3PM", "REB", "AST", "STL", "BLK", "TO", "PTS"]


def _categories(snap, each: bool = False) -> None:
    snap.settings.scoring = ScoringSettings(kind="categories", categories=NINE, each_category=each)


# ---- leagues where every category is a win or a loss ---------------------------------------------------


@pytest.mark.parametrize("each", [True, False])
def test_a_week_espn_hasnt_posted_still_counts_in_the_standings(each):
    """Nine results a week looked like nine weeks, so the week that had just ended vanished until ESPN posted it."""
    snap = make_snapshot(n_teams=5)  # an odd number of teams, so there are byes too
    _categories(snap, each)
    team, per = {t.id: t for t in snap.teams}, 9 if each else 1
    for m in snap.matchups:
        if m.matchup_period < 8:
            m.winner = "HOME"
            team[m.home_team_id].wins += 6 if each else 1
            team[m.away_team_id].wins += 3 if each else 0
            team[m.home_team_id].losses += 3 if each else 0
            team[m.away_team_id].losses += 6 if each else 1
    _start_week(snap, 9)  # week 8 is over and still undecided
    ctx = _ctx(snap)
    last = [m for m in snap.matchups if m.matchup_period == 8]
    assert {(m.home_team_id, m.away_team_id) for m in last} == {(a, b) for mp, a, b in remaining_schedule(ctx) if mp == 8}
    sim = simulate_season(ctx, MatchupModel(ctx, team_windows(ctx)), n=500)
    for t in snap.teams:
        games = per * sum(t.id in (m.home_team_id, m.away_team_id) for m in snap.matchups)
        assert sim[t.id]["proj_games"] == games


def test_a_category_courtside_doesnt_know_still_counts_in_the_record():
    """Ten results a week read as nine made 90 games look like ten weeks, and the last week vanished again."""
    snap = make_snapshot()
    _categories(snap, each=True)
    snap.settings.scoring.category_count = 10
    for m in snap.matchups:
        if m.matchup_period < 10:
            m.winner = "HOME"
    for t in snap.teams:
        t.wins, t.losses = 45, 45
    _start_week(snap, 11)
    ctx = _ctx(snap)
    assert {mp for mp, _, _ in remaining_schedule(ctx) if mp < 11} == {10}
    sim = simulate_season(ctx, MatchupModel(ctx, team_windows(ctx)), n=500)
    assert {r["proj_games"] for r in sim.values()} == {120}


def test_an_unposted_category_week_goes_to_whoever_won_more_categories():
    snap = make_snapshot()
    _categories(snap)
    _start_week(snap, 2)
    m = next(m for m in snap.matchups if m.matchup_period == 1)
    even = {"FGM": 40, "FGA": 80, "FTM": 20, "FTA": 25, "3PM": 10, "REB": 50, "AST": 30, "STL": 8, "BLK": 5, "TO": 12, "PTS": 110}
    m.home_stats, m.away_stats = dict(even), {**even, "FGM": 44, "TO": 9, "BLK": 7, "PTS": 104}
    assert categories_won(m.home_stats, m.away_stats, NINE) == (1, 3)  # fewer turnovers is the better number
    row = next(r for r in week_results(_ctx(snap), 1) if r["home_id"] == m.home_team_id)
    assert (row["home_score"], row["away_score"], row["winner"]) == (1, 3, "AWAY")  # it used to be a 0 to 0 tie


# ---- leagues that score offensive and defensive rebounds ------------------------------------------------


def test_scoring_the_two_kinds_of_rebound_alike_is_scoring_rebounds():
    """The same league written two ways. NBA.com's line has one number for rebounds, which scored nothing."""
    def engine(points: dict[str, float]) -> tuple[ProjectionEngine, dict]:
        snap = make_snapshot()
        snap.settings.scoring = ScoringSettings(points={"PTS": 1.0, "AST": 1.5, **points})
        line = {"PTS": 160.0, "REB": 80.0, "AST": 40.0, "FGM": 64.0, "FGA": 128.0, "FTM": 24.0, "FTA": 32.0, "3PM": 8.0, "3PA": 32.0}
        snap.players["1"].tracking = TrackingLine(season=2027, gp=8, minutes=240, actual=line, expected={**line, "REB": 100.0})
        e = ProjectionEngine(snap, model=None)
        return e, e.project_all()

    (one, a), (two, b) = engine({"REB": 1.2}), engine({"OREB": 1.2, "DREB": 1.2})
    assert a["1"].tracked_fp_pg == pytest.approx((160 + 96 + 60) / 8)
    assert (b["1"].tracked_fp_pg, b["1"].xfp_pg) == pytest.approx((a["1"].tracked_fp_pg, a["1"].xfp_pg))
    assert b["1"].xfp_pg - b["1"].tracked_fp_pg == pytest.approx(1.2 * 20 / 8)
    assert b["1"].fp_pg == pytest.approx(a["1"].fp_pg)
    for e in (one, two):
        e._effective_weights(["preseason"])
    assert two._importance == pytest.approx(one._importance)
    assert two._importance["REB"] > 0


# ---- the last weeks of a season -------------------------------------------------------------------------


def _two_week_rounds():
    snap = make_snapshot()
    snap.settings.playoff_round_weeks = [2, 2]
    snap.settings.matchup_periods = build_matchup_periods(snap.schedule, 12, [2, 2])
    return snap


def test_points_per_week_hold_up_through_the_last_weeks():
    """On the last day of the regular season, a week with one day left was averaged in as a full one."""
    snap = _two_week_rounds()
    mps = snap.settings.matchup_periods
    ppw = {}
    for day in (mps[12][0] - 7, mps[12][-1], mps[13][0] + 10, *mps[14]):
        snap.current_period = day
        snap.current_matchup_period = next(mp for mp, days in mps.items() if day in days)
        ppw[day] = league_strength(_ctx(snap), with_sim=False)
    usual, *late = [{ts.team_id: ts.ppw for ts in rows} for rows in ppw.values()]
    for weeks in late:
        assert all(0.55 < weeks[t] / usual[t] < 1.3 for t in usual)


def test_a_teams_players_add_up_to_its_points_per_week_on_the_last_day():
    snap = _two_week_rounds()
    snap.current_matchup_period = 14
    snap.current_period = snap.settings.matchup_periods[14][-1]
    ctx = _ctx(snap)
    for ts in league_strength(ctx, season_windows(ctx), with_sim=False):
        assert sum(p["per_week"] for p in ts.explanation["players"]) == pytest.approx(ts.ppw, rel=0.02)


def test_a_decided_last_matchup_keeps_its_score():
    """After the season the Overview said 0 to 0 and 50% for a final that was over."""
    snap = _playoff_league(4, 2, [1], {1: (9, 3), 2: (8, 4), 3: (6, 6), 4: (1, 11)})
    snap.matchups.append(_bracket_game(13, 1, 2, "AWAY"))
    _start_week(snap, 13)
    snap.current_period = snap.settings.matchup_periods[13][-1] + 1
    now = {ts.team_id: ts.current for ts in league_strength(_ctx(snap))}
    assert (now[1]["proj_score"], now[1]["opp_proj_score"], now[1]["win_prob"]) == (700.0, 900.0, 0.0)
    assert now[2]["win_prob"] == 1.0


@pytest.mark.parametrize("scores", [(900.0, 900.0), (890.0, 900.0)])
def test_a_decided_matchup_goes_to_the_leagues_winner(scores):
    """A level final goes to a tiebreak, which the scores don't show: it read 50% beside a certain title."""
    snap = _playoff_league(4, 2, [1], {1: (9, 3), 2: (8, 4), 3: (6, 6), 4: (1, 11)})
    final = _bracket_game(13, 1, 2, "HOME")
    final.home_score, final.away_score = scores
    snap.matchups.append(final)
    _start_week(snap, 13)
    snap.current_period = snap.settings.matchup_periods[13][-1] + 1
    now = {ts.team_id: (ts.current["win_prob"], ts.title_odds) for ts in league_strength(_ctx(snap)) if ts.current}
    assert now[1] == (1.0, 1.0) and now[2] == (0.0, 0.0)


def test_a_week_decided_on_its_last_day_counts_once():
    """It was in the weeks played and in the weeks ahead."""
    snap = make_snapshot()
    for m in snap.matchups:
        if m.matchup_period <= 5:
            m.winner, m.home_score, m.away_score = "HOME", 900.0 + m.home_team_id, 700.0 + m.away_team_id
    snap.current_matchup_period, snap.current_period = 5, snap.settings.matchup_periods[5][-1]
    evening = {ts.team_id: ts.power_score for ts in league_strength(_ctx(snap), with_sim=False)}
    _start_week(snap, 6)
    morning = {ts.team_id: ts.power_score for ts in league_strength(_ctx(snap), with_sim=False)}
    assert evening == pytest.approx(morning, abs=0.01)


@pytest.mark.parametrize("day", [0, 1])  # the evening the final is decided, and the day after
@pytest.mark.parametrize("consolation", [False, True])
def test_the_rankings_after_the_season_are_the_seasons_own(consolation, day):
    """With no week left to look ahead to, the last matchup's scores put the runner-up behind teams that missed the final."""
    records = {1: (9, 3), 2: (8, 4), 3: (7, 5), 4: (6, 6), 5: (4, 8), 6: (2, 10)}
    snap = _playoff_league(6, 2, [1], records)
    for m in snap.matchups:  # weekly scores in the order of the records
        m.home_score, m.away_score = 1000.0 - 10 * m.home_team_id, 1000.0 - 10 * m.away_team_id
    snap.matchups.append(_bracket_game(13, 1, 2, "HOME"))
    if consolation:
        snap.matchups += [_bracket_game(13, 5, 3, "HOME", tier="LOSERS_CONSOLATION_LADDER"),
                          _bracket_game(13, 6, 4, "HOME", tier="LOSERS_CONSOLATION_LADDER")]
    _start_week(snap, 13)
    snap.current_period = snap.settings.matchup_periods[13][-1] + day
    rows = league_strength(_ctx(snap))
    assert [ts.team_id for ts in rows] == [1, 2, 3, 4, 5, 6] and {ts.near_weeks for ts in rows} == {0}


@pytest.mark.parametrize("bye", [False, True])
def test_the_last_regular_week_decided_counts_once_in_both_rankings(bye):
    snap = _playoff_league(5 if bye else 4, 2, [2], {t: (6, 6) for t in range(1, 6 if bye else 5)})
    for m in snap.matchups:
        m.home_score, m.away_score = 900.0 + 9 * m.home_team_id, 900.0 + 9 * m.away_team_id
    if bye:  # a bye nobody marks as decided
        idle = {1, 2, 3, 4, 5} - {t for m in snap.matchups if m.matchup_period == 12 for t in (m.home_team_id, m.away_team_id)}
        snap.matchups.append(Matchup(matchup_period=12, home_team_id=idle.pop(), away_team_id=None))
    scores = []
    snap.current_matchup_period, snap.current_period = 12, snap.settings.matchup_periods[12][-1]
    scores.append({ts.team_id: (ts.power_score, ts.ros_score) for ts in league_strength(_ctx(snap), with_sim=False)})
    _start_week(snap, 13)
    scores.append({ts.team_id: (ts.power_score, ts.ros_score) for ts in league_strength(_ctx(snap), with_sim=False)})
    for t, evening in scores[0].items():
        assert evening == pytest.approx(scores[1][t], abs=0.02)


def test_one_empty_slot_on_the_last_day_isnt_a_weak_spot():
    """Read as a rate per week, a single empty slot on the season's last day was four a week, and a problem to fix."""
    snap = _two_week_rounds()
    snap.current_matchup_period, snap.current_period = 14, snap.settings.matchup_periods[14][-1]
    ctx = _ctx(snap)
    windows = team_windows(ctx)
    average = sum(w.empty_slot_games for w in windows.values()) / len(windows)
    for more, expected in ((0.9, False), (1.5, True)):
        mine = replace(windows[1], empty_slot_games=average + more)
        assert any(i["kind"] == "empty_slots" for i in diagnose(ctx, 1, mine, windows)) == expected


def test_a_league_without_a_schedule_keeps_this_week_in_its_rankings():
    snap = make_snapshot()
    snap.matchups = []
    _start_week(snap, max(snap.settings.matchup_periods) - 1)
    assert {ts.near_weeks for ts in league_strength(_ctx(snap), with_sim=False)} == {2}


def test_a_final_in_progress_with_one_team_far_ahead():
    snap = _playoff_league(4, 2, [1], {1: (9, 3), 2: (8, 4), 3: (6, 6), 4: (1, 11)})
    final = _bracket_game(13, 1, 2)
    final.home_score, final.away_score = 200.0, 5000.0
    snap.matchups.append(final)
    _start_week(snap, 13)
    ctx = _ctx(snap)
    out = simulate_season(ctx, MatchupModel(ctx, team_windows(ctx)))
    assert [out[t]["title_odds"] for t in (1, 2, 3, 4)] == [0.0, 1.0, 0.0, 0.0]


def test_the_team_pages_spread_is_the_one_the_odds_use():
    snap = _two_week_rounds()
    snap.current_matchup_period, snap.current_period = 12, snap.settings.matchup_periods[12][0]
    ctx = _ctx(snap)
    windows, season = team_windows(ctx), season_windows(ctx)

    class Analysis:
        snapshot = snap
    Analysis.ctx, Analysis.windows, Analysis.season, Analysis.proj = ctx, windows, season, ctx.proj
    Analysis.strength = staticmethod(lambda: [])
    import app.services.present as present
    rows, present.player_rows = present.player_rows, lambda a, ids: [{"id": p} for p in ids]
    try:
        upcoming = team_detail(Analysis, 1)["upcoming"]
    finally:
        present.player_rows = rows
    mm = MatchupModel(ctx, season)
    assert ctx.late_week_cv(14) > 0
    assert [w["proj_sd"] for w in upcoming] == pytest.approx([mm.dist(1, w["matchup_period"])[1] ** 0.5 for w in upcoming], abs=0.06)


# ---- trades and pickups ----------------------------------------------------------------------------------


@pytest.mark.parametrize("day", ["start", "playoffs"])
def test_a_category_trades_range_agrees_with_its_chance(day):
    """80% ranges all below zero sat beside a 26% chance that the trade helps: the spread was divided by calendar
    weeks and the change by matchups, and a two-week playoff matchup is one of those."""
    snap = _two_week_rounds()
    _categories(snap)
    _start_week(snap, 1 if day == "start" else 13)
    ev = TradeEvaluator(_ctx(snap))
    seen = 0
    for a in range(1, 9):
        for b in range(9, 17):
            for side in ev.evaluate(1, 2, [str(a)], [str(b)], with_sim=False)["sides"]:
                if side["delta_sd_per_week"]:
                    seen += 1
                    assert (side["range_low_per_week"] > 0) == (side["p_gain"] > 0.9)
                    assert (side["range_high_per_week"] < 0) == (side["p_gain"] < 0.1)
    assert seen > 50


def test_stat_lines_add_up_to_the_points_beside_them():
    snap = make_snapshot(injured={"9": "OUT", "3": "DAY_TO_DAY"})
    _start_week(snap, 5)
    ctx = _ctx(snap)
    for res in team_windows(ctx).values():
        assert sum(ctx.scoring.breakdown(res.stats).values()) == pytest.approx(res.mean)
    side = TradeEvaluator(ctx).evaluate(1, 2, ["1"], ["10"], with_sim=False)["sides"][0]
    assert sum(s["delta_per_week"] for s in side["stats"]) == pytest.approx(side["delta_per_week"])


def test_a_category_pickup_and_a_trade_mean_the_same_by_a_week():
    snap = _two_week_rounds()
    _categories(snap)
    _start_week(snap, 13)
    for e in snap.team(1).roster[4:]:  # poor enough that there's something to pick up
        for line in snap.players[e.player_id].history:
            line.stats = {k: v * 0.2 for k, v in line.stats.items()}
    ctx = _ctx(snap)
    windows = team_windows(ctx)
    moves = add_drop_moves(ctx, 1, windows[1], league=windows)
    assert moves
    assert all(m["delta_per_week"] == pytest.approx(m["delta_ros"] / 2) for m in moves)  # two matchups are left


def test_a_gain_from_nothing_isnt_too_small_to_matter():
    snap = make_snapshot()
    for e in snap.team(1).roster:
        snap.players[e.player_id].fantasy_team_id = None
    snap.team(1).roster = []
    snap.players = {p: x for p, x in snap.players.items() if x.fantasy_team_id is not None}  # nobody to pick up either
    side = TradeEvaluator(_ctx(snap)).evaluate(1, 2, [], ["9"], with_sim=False)["sides"][0]
    assert side["delta_per_week"] > 0 and side["delta_pct"] == 1.0
    assert side["grade"] == "strong win"


# ---- injuries --------------------------------------------------------------------------------------------


def test_a_teammates_finished_game_isnt_one_he_has_still_to_miss():
    snap = make_snapshot()
    star, mate, _ = _pro_teammates(_ctx(snap))
    team = snap.players[star].pro_team
    today = next(d for d in range(8, 20) if team in snap.schedule.games[d])
    snap.current_period, snap.current_matchup_period = today, 2
    snap.fetched_at = datetime(2026, 11, 1, 4, tzinfo=timezone.utc)
    snap.players[star].injury_status = "OUT"
    snap.players[star].expected_return = snap.schedule.period_dates[today + 40]
    counts = {}
    for state, hours in (("upcoming", 2), ("final", -6)):
        snap.schedule.team_tips[today] = {t: snap.fetched_at + timedelta(hours=hours) for t in snap.schedule.games[today]}
        ctx = _ctx(snap)
        assert ctx.today_state(team) == state
        week = ctx.days[:7]
        effect = ctx.teammate_effect(mate, week)
        counts[state] = dict(effect["out"])[star]
        left = sum(d in ctx.team_days[team] for d in week) - (state == "final")
        assert counts[state] == pytest.approx(left, abs=0.2)
    assert counts["upcoming"] - counts["final"] == pytest.approx(1.0, abs=0.1)


def test_a_suspension_ends_on_its_date():
    """A date that took in none of his team's games was read as no date at all, which cost him three."""
    snap = make_snapshot()
    p = snap.players["1"]
    days = [d for d in range(2, 30) if p.pro_team in snap.schedule.games[d]]
    snap.current_period = days[0] - 1
    p.injury_status = "SUSPENSION"

    def out(day: int | None) -> float:
        p.expected_return = snap.schedule.period_dates[day] if day else None
        return ProjectionEngine(snap, model=None).project_all()["1"].games_out

    assert [out(days[0]), out(days[1]), out(days[2])] == [0, 1, 2]
    assert out(None) == out(days[0] - 1 - 1 or 1) == 3  # no date, or one that has passed
    snap.current_period = days[1]  # the night he's back, with minutes already in
    p.recent_games.append(GameLog(season=snap.settings.season, period=days[1], team=p.pro_team, minutes=30.0, stats={"PTS": 20.0}))
    assert out(days[1]) == 0


# ---- requests and files --------------------------------------------------------------------------------------


@pytest.mark.parametrize("body", ['{"points": {"PTS": 1e999}}', '{"points": {"PTS": NaN}}', '{"points": {"PTS": 1e308}}',
                                  '{"points": {"PTS": 1}, "roster_slots": {"UT": -1}}', '{"points": {"\\ud83d": "x"}}'])
def test_impossible_scoring_is_refused_and_the_league_still_opens(client, body):  # noqa: F811
    """Infinity was saved as nothing, and after that no page of the league would open."""
    user_id, auth = _user()
    league = _league(user_id)
    r = client.put(f"/api/leagues/{league}/settings", content=body, headers={**auth, "Content-Type": "application/json"})
    assert r.status_code == 422 and r.json()["detail"][0]["msg"]
    assert client.get(f"/api/leagues/{league}/teams/1", headers=auth).status_code == 200


def test_impossible_values_get_a_plain_refusal(client):  # noqa: F811
    user_id, auth = _user()
    league, huge = _league(user_id), 2 ** 70
    base = f"/api/leagues/{league}"
    assert client.get(f"{base}/activity?limit=-{huge}", headers=auth).status_code == 422
    assert client.delete(f"{base}/trades/board/{huge}", headers=auth).status_code == 422
    for body in ('{"sync_interval_hours": 1e999}', '{"name": "\\ud83d"}'):
        r = client.patch(base, content=body, headers={**auth, "Content-Type": "application/json"})
        assert r.status_code == 422 and "input" not in r.json()["detail"][0]


def test_a_refused_sign_up_doesnt_repeat_the_password(client):  # noqa: F811
    r = client.post("/api/auth/register", json={"email": "someone@example.com", "password": "short77", "display_name": "S"})
    assert r.status_code == 422 and "short77" not in r.text


def test_a_full_snapshot_of_a_normal_size_can_be_imported(client, monkeypatch):  # noqa: F811
    snap = make_snapshot()
    for p in snap.players.values():  # real ones hold a season of box scores: about 3 MB in all
        p.recent_games = [GameLog(season=2026, period=-k, team=p.pro_team, minutes=30.0, stats={s: 1.2345 for s in NINE})
                          for k in range(1, 330)]
    data = snap.model_dump_json().encode()
    assert 2 * 1024 * 1024 < len(data) < 5 * 1024 * 1024
    spec = parse_upload("league.json", data)
    _quiet_sync(monkeypatch, FileConnector(spec, 2027, "Mine"))
    _, auth = _user()
    r = client.post("/api/leagues/import", files={"file": ("league.json", data)}, headers=auth)
    assert r.status_code == 201, r.text


def test_a_player_listed_on_two_teams_stays_on_the_first_and_is_reported(monkeypatch):
    class Pool:
        def __init__(self, **_):
            pass

        def fetch_snapshot(self):
            snap = make_snapshot()
            for pid, name in {"1": "Al", "2": "Bo", "3": "Cy"}.items():
                snap.players[pid].name = name
            return snap

    monkeypatch.setattr(demo, "DemoConnector", Pool)
    rows = "team,player\nReds,Al\nReds,Bo\nReds,Bo\nBlues,Al\nBlues,Cy\n"
    snap = FileConnector(parse_upload("league.csv", rows.encode()), 2027, "Mine").fetch_snapshot()
    assert [[e.player_id for e in t.roster] for t in snap.teams] == [["1", "2"], ["3"]]
    assert snap.players["1"].fantasy_team_id == 1
    assert snap.warnings == ["Reds: left out 'Bo', already on Reds", "Blues: left out 'Al', already on Reds"]


def test_a_player_on_two_teams_in_a_whole_league_file_is_reported():
    snap = make_snapshot()
    first, second = snap.teams[:2]
    twice = first.roster[0].player_id
    second.roster.append(first.roster[0].model_copy())
    name = snap.players[twice].name
    got = FileConnector({"snapshot": snap.model_dump(mode="json")}, 2027, "Mine").fetch_snapshot()
    assert [t.id for t in got.teams for e in t.roster if e.player_id == twice] == [first.id]
    assert got.warnings == [f"{second.name}: left out '{name}', already on {first.name}"]


def test_the_same_warning_isnt_logged_at_every_refresh(client, monkeypatch):  # noqa: F811
    user_id, _ = _user()
    league = _league(user_id, source="file")

    class Source:
        def fetch_snapshot(self):
            snap = make_snapshot()
            snap.source, snap.warnings = "file", ["Blues: left out 'Al', already on Reds"]
            return snap

    _quiet_sync(monkeypatch, Source())
    for _ in range(3):
        sync.run_sync(league, "manual")
    with SessionLocal() as db:
        said = db.scalars(select(Activity).where(Activity.league_id == league, Activity.kind == "warning")).all()
    assert len(said) == 1


def test_a_league_too_big_for_a_code_says_so(client):  # noqa: F811
    user_id, auth = _user()
    league = _league(user_id, source="file")
    with SessionLocal() as db:
        noise = "".join(random.Random(1).choices("0123456789abcdef", k=200_000))
        db.get(League, league).connector_config = encrypt_json({"spec": {"notes": noise}})
        db.commit()
    r = client.post(f"/api/leagues/{league}/share-code", json={}, headers=auth)
    assert r.status_code == 400 and "too big for a code" in r.json()["detail"]


def test_a_file_with_infinite_scoring_is_refused():
    spec = parse_upload("league.json", json.dumps({"teams": [], "scoring": {"points": {"PTS": float("inf")}}}).encode())
    with pytest.raises((ValueError, ConnectorError)):
        ScoringSettings.model_validate(spec["scoring"])


def test_playoff_odds_with_level_records_and_two_unposted_weeks():
    """Two finished weeks ESPN hasn't posted both count, and the tiebreak rule settles level records."""
    odds = {}
    for rule in ("HEAD_TO_HEAD", "TOTAL_POINTS_SCORED"):
        snap = make_snapshot()
        snap.settings.playoff_seeding_tiebreaker = rule
        team = {t.id: t for t in snap.teams}
        for m in snap.matchups:
            home_wins = m.home_team_id < m.away_team_id
            m.home_score, m.away_score = (900.0, 800.0) if home_wins else (800.0, 900.0)
            if m.matchup_period <= 10:
                m.winner = "HOME" if home_wins else "AWAY"
                w, lost = (m.home_team_id, m.away_team_id) if home_wins else (m.away_team_id, m.home_team_id)
                team[w].wins, team[lost].losses = team[w].wins + 1, team[lost].losses + 1
        for t in snap.teams:
            t.points_for = 10_000.0 - t.id
        _start_week(snap, 13)
        ctx = _ctx(snap)
        assert sorted({mp for mp, _, _ in remaining_schedule(ctx)}) == [11, 12]
        odds[rule] = simulate_season(ctx, MatchupModel(ctx, team_windows(ctx)))
        assert [odds[rule][t]["playoff_odds"] for t in (1, 2, 3, 4)] == [1.0, 1.0, 0.0, 0.0]
