"""Regression tests for the bugs the 0.5.10 code review found: the season simulation, the matchup simulator,
refreshes that got stuck, the trade evaluator's shared caches, and the desktop engine's local-only guard."""

from __future__ import annotations

import asyncio
import json
import threading
import time as clock
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone

import httpx
import numpy as np
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError

import fbb.strength as S
from app.config import get_settings
from app.db import SessionLocal
from app.main import app, saved_at_once
from app.orm import Activity, League, LeagueMember, PlayerOverrideRow, Snapshot, User
from app.routers import leagues as leagues_router
from app.schemas import EspnConfig, SharedLeague
from app.security import create_token, encrypt_json
from app.services import sync
from app.services.analysis import _counts_from, get_analysis, latest_snapshot_row, pack_snapshot, unpack_snapshot
from factories import make_snapshot
from fbb.connectors import espn
from fbb.connectors.base import ConnectorError
from fbb.connectors.fileimport import parse_upload
from fbb.boxscore import EVENTS
from fbb.context import AnalysisContext
from fbb.improve import streaming_moves
from fbb.matchup_sim import MatchupSimulator
from fbb.models import Matchup, ScoringSettings
from fbb.projections import ProjectionEngine
from fbb.rosters import SeasonRoster
from fbb.schedule import build_matchup_periods
from fbb.strength import MatchupModel, league_bracket, league_strength, simulate_season, team_windows
from fbb.trades import TradeEvaluator
from fbb.xfp import EASTERN


def _ctx(snap) -> AnalysisContext:
    return AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())


def _start_week(snap, mp: int) -> None:
    snap.current_matchup_period = mp
    snap.current_period = snap.settings.matchup_periods[mp][0]


# ---- season simulation: points already scored -------------------------------------------------------


def test_the_season_simulation_keeps_points_already_scored():
    snap = make_snapshot()
    _start_week(snap, 2)
    m = next(m for m in snap.matchups if m.matchup_period == 1)
    m.home_score, m.away_score = 1400.0, 1300.0  # week 1 is over; ESPN hasn't posted the result
    ctx = _ctx(snap)
    mm = MatchupModel(ctx, team_windows(ctx))
    rng = np.random.default_rng(0)
    level = 1 + S.SEASON_TEAM_CV * rng.standard_normal((5000, 2))
    margin = S._margin(mm, m.home_team_id, m.away_team_id, 1, level[:, 0], level[:, 1], rng)
    # It used to scale the final scores by each team's simulated level, and the 100-point winner lost 30% of seasons.
    assert (margin > 0).all()
    assert margin.mean() == pytest.approx(100.0, abs=1.0)


def test_a_week_in_progress_only_moves_by_the_points_still_to_come():
    snap = make_snapshot()
    m = next(m for m in snap.matchups if m.matchup_period == 1)
    ctx = _ctx(snap)
    base = MatchupModel(ctx, team_windows(ctx))
    left_home = base.parts(m.home_team_id, 1)[0]
    m.home_score, m.away_score = 5000.0, 5000.0  # far more on the board than is left to play
    mm = MatchupModel(ctx, team_windows(ctx))
    assert mm.parts(m.home_team_id, 1) == pytest.approx((left_home, 5000.0, base.parts(m.home_team_id, 1)[2]))
    rng = np.random.default_rng(1)
    level = 1 + S.SEASON_TEAM_CV * rng.standard_normal((5000, 2))
    spread = S._margin(mm, m.home_team_id, m.away_team_id, 1, level[:, 0], level[:, 1], rng).std()
    same = S._margin(base, m.home_team_id, m.away_team_id, 1, level[:, 0], level[:, 1], rng).std()
    assert spread == pytest.approx(same, rel=0.05)  # the 5,000 already scored add nothing to the spread


def test_a_finished_last_week_gives_its_winner_the_win_in_every_simulated_season():
    snap = make_snapshot()
    team = {t.id: t for t in snap.teams}
    for m in snap.matchups:
        if m.matchup_period < 12:
            m.winner = "HOME"
            team[m.home_team_id].wins += 1
            team[m.away_team_id].losses += 1
        else:
            m.home_score, m.away_score = 1300.0, 1400.0  # the away team won week 12, not posted yet
    _start_week(snap, 13)
    last = [m for m in snap.matchups if m.matchup_period == 12]
    st = {ts.team_id: ts for ts in league_strength(_ctx(snap))}
    for m in last:
        assert st[m.away_team_id].proj_wins == pytest.approx(team[m.away_team_id].wins + 1)
        assert st[m.home_team_id].proj_wins == pytest.approx(team[m.home_team_id].wins)


# ---- season simulation: the playoffs as they stand ---------------------------------------------------


def _playoff_league(n_teams: int, playoff_teams: int, rounds: list[int], records: dict[int, tuple[int, int]]):
    snap = make_snapshot(n_teams=n_teams)
    snap.settings.playoff_teams = playoff_teams
    snap.settings.playoff_round_weeks = rounds
    snap.settings.matchup_periods = build_matchup_periods(snap.schedule, 12, rounds)
    for t in snap.teams:
        t.wins, t.losses = records[t.id]
        t.points_for = 1000.0 * t.wins
    for m in snap.matchups:
        m.winner = "HOME"
    return snap


def _bracket_game(mp: int, home: int, away: int, winner: str = "UNDECIDED", tier: str = "WINNERS_BRACKET") -> Matchup:
    scores = {"HOME": (900.0, 700.0), "AWAY": (700.0, 900.0), "UNDECIDED": (0.0, 0.0)}[winner]
    return Matchup(matchup_period=mp, home_team_id=home, away_team_id=away, home_score=scores[0], away_score=scores[1],
                   winner=winner, is_playoff=True, playoff_tier=tier)


def test_title_odds_follow_the_real_bracket_in_the_championship_week():
    records = {1: (9, 3), 2: (8, 4), 3: (7, 5), 4: (6, 6), 5: (4, 8), 6: (2, 10)}
    snap = _playoff_league(6, 4, [1, 1], records)
    snap.matchups += [
        _bracket_game(13, 1, 4, "AWAY"), _bracket_game(13, 2, 3, "HOME"),  # the semifinals: 4 upset 1, 2 beat 3
        _bracket_game(13, 5, 6, "HOME", tier="LOSERS_CONSOLATION_LADDER"),
        _bracket_game(14, 4, 2),  # the final
        _bracket_game(14, 1, 3, tier="WINNERS_CONSOLATION_LADDER"),  # third place: not a title game
    ]
    _start_week(snap, 14)
    ctx = _ctx(snap)
    out = simulate_season(ctx, MatchupModel(ctx, team_windows(ctx)))
    # It used to seed and replay the whole bracket, so teams already knocked out kept title odds.
    assert [out[t]["title_odds"] for t in (1, 3, 5, 6)] == [0.0, 0.0, 0.0, 0.0]
    assert out[2]["title_odds"] + out[4]["title_odds"] == pytest.approx(1.0)
    assert 0.02 < out[4]["title_odds"] < 0.98
    assert [out[t]["playoff_odds"] for t in range(1, 7)] == [1.0, 1.0, 1.0, 1.0, 0.0, 0.0]
    assert [out[t]["avg_seed"] for t in (1, 2, 3, 4)] == [1.0, 2.0, 3.0, 4.0]


def test_a_decided_first_round_game_stands_while_the_other_is_played():
    records = {1: (9, 3), 2: (8, 4), 3: (7, 5), 4: (6, 6)}
    snap = _playoff_league(4, 4, [1, 1], records)
    snap.matchups += [_bracket_game(13, 1, 4, "AWAY"), _bracket_game(13, 2, 3)]
    _start_week(snap, 13)
    ctx = _ctx(snap)
    out = simulate_season(ctx, MatchupModel(ctx, team_windows(ctx)))
    assert out[1]["title_odds"] == 0.0  # lost its semifinal
    assert all(out[t]["title_odds"] > 0 for t in (2, 3, 4))
    assert sum(out[t]["title_odds"] for t in (2, 3, 4)) == pytest.approx(1.0)


def test_first_round_byes_are_the_best_records_without_a_game():
    records = {1: (11, 1), 2: (10, 2), 3: (8, 4), 4: (7, 5), 5: (6, 6), 6: (5, 7), 7: (2, 10), 8: (1, 11)}
    snap = _playoff_league(8, 6, [1, 1, 1], records)
    snap.matchups += [_bracket_game(13, 3, 6), _bracket_game(13, 4, 5)]  # seeds 1 and 2 sit this round out
    _start_week(snap, 13)
    ctx = _ctx(snap)
    col = {t.id: i for i, t in enumerate(snap.teams)}
    playoff_mps = sorted(mp for mp in snap.settings.matchup_periods if mp > 12)
    live = league_bracket(ctx, col, playoff_mps)
    ids = [t.id for t in snap.teams]
    slots = [ids[c] if c >= 0 else None for c in live.slots]
    # Seed 1 waits for the winner of 4 v 5, seed 2 for the winner of 3 v 6.
    assert [set(slots[i:i + 2]) for i in range(0, 8, 2)] == [{1, None}, {4, 5}, {2, None}, {3, 6}]
    out = simulate_season(ctx, MatchupModel(ctx, team_windows(ctx)))
    assert out[7]["title_odds"] == out[8]["title_odds"] == 0.0
    assert all(out[t]["title_odds"] > 0 for t in range(1, 7))
    assert [out[t]["playoff_odds"] for t in (1, 2, 7, 8)] == [1.0, 1.0, 0.0, 0.0]


def test_without_bracket_games_the_bracket_is_seeded_from_the_standings():
    records = {1: (9, 3), 2: (8, 4), 3: (7, 5), 4: (6, 6)}
    snap = _playoff_league(4, 4, [1, 1], records)
    ctx = _ctx(snap)
    col = {t.id: i for i, t in enumerate(snap.teams)}
    assert league_bracket(ctx, col, [13, 14]) is None  # the regular season: nothing listed
    snap.matchups += [_bracket_game(13, 1, 4, tier=None), _bracket_game(13, 2, 3, tier=None)]
    assert league_bracket(_ctx(snap), col, [13, 14]) is None  # a source that doesn't mark bracket games
    # A listing this can't read (three teams left in a four-team bracket's final) is left to the standings too.
    snap.matchups += [_bracket_game(14, 1, 2), _bracket_game(14, 3, 4)]
    for m in snap.matchups:
        if m.matchup_period > 12:
            m.playoff_tier = "WINNERS_BRACKET"
    assert league_bracket(_ctx(snap), col, [13, 14]) is None


def test_espn_bracket_games_are_marked():
    data = {"schedule": [
        {"matchupPeriodId": 20, "playoffTierType": "WINNERS_BRACKET", "home": {"teamId": 1}, "away": {"teamId": 4}},
        {"matchupPeriodId": 20, "playoffTierType": "LOSERS_CONSOLATION_LADDER", "home": {"teamId": 5}, "away": {"teamId": 6}},
        {"matchupPeriodId": 3, "playoffTierType": "NONE", "home": {"teamId": 1}, "away": {"teamId": 2}},
        {"matchupPeriodId": 4, "home": {"teamId": 1}, "away": {"teamId": 2}},
    ]}
    assert [m.playoff_tier for m in espn.parse_matchups(data, 19)] == ["WINNERS_BRACKET", "LOSERS_CONSOLATION_LADDER",
                                                                       "NONE", None]


# ---- matchup simulator: double-doubles ---------------------------------------------------------------


def test_double_doubles_add_up_over_a_week_in_a_category_league():
    snap = make_snapshot()
    snap.settings.scoring = ScoringSettings(kind="categories", categories=["PTS", "REB", "DD"], points={})
    ctx = _ctx(snap)
    r = MatchupSimulator(ctx, seed=4).simulate(1, 2, 2, n=6000)
    row = next(x for x in r["categories"]["rows"] if x["category"] == "DD")
    days = ctx.matchup_days(2)
    expected = [ctx.project_window(ctx.team_roster(t), days, track_stats=True, team_id=t).stats_by_mp[2]["DD"] for t in (1, 2)]
    # A week's total used to be capped at one, so the category tied in 96% of weeks.
    assert expected[0] > 2 and expected[1] > 2
    assert row["a_mean"] == pytest.approx(expected[0], rel=0.1)
    assert row["b_mean"] == pytest.approx(expected[1], rel=0.1)
    assert row["tie"] < 0.5


def test_a_player_gets_at_most_one_double_double_a_game():
    snap = make_snapshot()
    ctx = _ctx(snap)
    pid = ctx.team_roster(1)[0]
    ctx.proj[pid].per_game["DD"] = 0.9
    sim = MatchupSimulator(ctx, seed=2)
    days = ctx.matchup_days(2)
    players, plans = sim._plan([pid], days, set())
    totals = sim._simulate_team(players, plans, 4000)[0]
    dd = totals[:, EVENTS.index("DD")]
    games = sum(1 for d in days if ctx.p_play(pid).get(d, 0) > 0)
    assert dd.max() <= games
    assert dd.mean() == pytest.approx(0.9 * sum(ctx.p_play(pid).get(d, 0) for d in days), rel=0.08)


# ---- projections: a return date that has passed -------------------------------------------------------


def test_a_past_return_date_doesnt_clear_an_out_player():
    snap = make_snapshot()
    snap.current_period = 20
    today = snap.schedule.period_dates[20]
    p = snap.players["1"]
    p.injury_status = "OUT"

    def back(return_date) -> list[float]:
        p.expected_return = return_date
        return ProjectionEngine(snap, model=None).project_all()["1"].chance_back

    undated = back(None)
    assert 0 < undated[0] < 0.6  # he hasn't played this season: a long absence so far
    assert back(today - timedelta(days=3)) == undated  # it used to be 0 games out: back already
    assert back(today) == undated
    week_away = snap.schedule.team_games_between(p.pro_team, 20, 26)
    assert back(today + timedelta(days=7)).count(0.0) == week_away
    p.injury_note = "Expected to miss 6-8 weeks"
    assert back(today - timedelta(days=3)).count(0.0) > 20  # with a stale date, the note still counts


# ---- trade evaluator: one cache, many threads ---------------------------------------------------------


def test_the_trade_evaluators_window_cache_survives_concurrent_searches(monkeypatch):
    snap = make_snapshot()
    ctx = _ctx(snap)
    ev = TradeEvaluator(ctx)
    monkeypatch.setattr(TradeEvaluator, "WINDOW_CACHE", 3)  # constant eviction: the old cache raised KeyError
    rosters = [SeasonRoster(ctx.team_roster(t)[:k]) for t in (1, 2, 3, 4) for k in (5, 6, 7)]
    errors: list[BaseException] = []

    def search(offset: int) -> None:
        try:
            for i in range(60):
                r = rosters[(i + offset) % len(rosters)]
                assert ev._window(1, r).mean == pytest.approx(ctx.project_window(r.roster, team_id=1).mean)
        except BaseException as exc:  # noqa: BLE001 - reported below, in the test's own thread
            errors.append(exc)

    threads = [threading.Thread(target=search, args=(k,)) for k in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert len(ev._windows) <= 3


# ---- refreshes -----------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
        yield c


def _user(name: str = "Someone") -> tuple[str, dict]:
    with SessionLocal() as db:
        user = User(email=f"{uuid.uuid4().hex}@example.com", display_name=name, password_hash="!")
        db.add(user)
        db.commit()
        return user.id, {"Authorization": f"Bearer {create_token(user.id)}"}


def _league(owner_id: str, source: str = "demo", snap=None) -> str:
    with SessionLocal() as db:
        league = League(name="Test", season=2027, source=source, owner_id=owner_id, last_sync_status="ok",
                        connector_config=encrypt_json({"league_id": "1"}))
        db.add(league)
        db.flush()
        db.add(LeagueMember(league_id=league.id, user_id=owner_id, role="owner"))
        db.add(Snapshot(league_id=league.id, source=source, data=pack_snapshot(snap or make_snapshot())))
        db.commit()
        return league.id


class _Connector:
    def fetch_snapshot(self):
        snap = make_snapshot()
        snap.source = "demo"
        return snap


def _status(league_id: str) -> tuple[str, str | None]:
    with SessionLocal() as db:
        league = db.get(League, league_id)
        return league.last_sync_status, league.last_sync_error


def test_a_refresh_that_fails_after_the_fetch_isnt_left_running(client, monkeypatch):
    user_id, _ = _user()
    league_id = _league(user_id)
    monkeypatch.setattr(sync, "build_connector", lambda league: _Connector())
    monkeypatch.setattr(sync, "fetch_missing_bios", lambda *a, **k: 0)
    monkeypatch.setattr(sync, "attach_tracking", lambda *a, **k: 0)

    def broken(*args, **kwargs):
        raise KeyError("a player ESPN sent in a shape nobody expected")

    with monkeypatch.context() as patch:
        patch.setattr(sync, "_record_projection_history", broken)
        sync.run_sync(league_id)
    # It used to stay "running", which every later refresh skips: old data until the app restarted.
    status, error = _status(league_id)
    assert status == "error" and "Unexpected error" in error
    # No longer skipped as running: tried again 5 minutes later (sync.RETRY_FIRST), not straight away.
    assert league_id not in sync.due_leagues()
    assert league_id in sync.due_leagues(datetime.now(timezone.utc) + sync.RETRY_FIRST)
    sync.run_sync(league_id)
    assert _status(league_id) == ("ok", None)


# ---- a failed refresh is retried soon, and says so calmly ---------------------------------------------


class _Flaky:
    """A league source that can't be reached for the first ``down`` refreshes."""

    def __init__(self, down: int):
        self.down = down
        self.calls = 0

    def fetch_snapshot(self):
        self.calls += 1
        if self.calls <= self.down:
            raise ConnectorError("Couldn't reach ESPN: it took too long to answer.")
        return _Connector().fetch_snapshot()


def _quiet_sync(monkeypatch, connector) -> list[dict]:
    """Run syncs against ``connector`` without the optional extras, and collect what they push to pages."""
    events: list[dict] = []
    monkeypatch.setattr(sync, "build_connector", lambda league: connector)
    monkeypatch.setattr(sync, "fetch_missing_bios", lambda *a, **k: 0)
    monkeypatch.setattr(sync, "attach_tracking", lambda *a, **k: 0)
    monkeypatch.setattr(sync.hub, "publish", lambda league_id, ev: events.append(ev))
    return events


def test_a_failed_refresh_is_tried_again_in_5_minutes_then_backs_off(client, monkeypatch):
    user_id, _ = _user()
    league_id = _league(user_id)
    source = _Flaky(down=3)
    events = _quiet_sync(monkeypatch, source)
    with SessionLocal() as db:  # synced 2 minutes ago, so the hourly schedule alone would wait about an hour
        db.get(League, league_id).last_synced_at = datetime.now(timezone.utc) - timedelta(minutes=2)
        db.commit()

    waits = []
    for _ in range(3):
        before = datetime.now(timezone.utc)
        sync.run_sync(league_id, "scheduled")
        at = sync.retry_at(league_id)
        waits.append(round((at - before).total_seconds() / 60))
        assert league_id not in sync.due_leagues(at - timedelta(seconds=5))
        assert league_id in sync.due_leagues(at)
    assert waits == [5, 10, 20]
    assert _status(league_id) == ("error", "Couldn't reach ESPN: it took too long to answer.")
    failed = [ev for ev in events if ev["type"] == "sync_failed"]
    assert [ev["reason"] for ev in failed] == ["scheduled"] * 3 and all(ev["retry_at"] for ev in failed)
    with SessionLocal() as db:  # one line in the league feed for the run of failures, not one per try
        kinds = [a.kind for a in db.scalars(select(Activity).where(Activity.league_id == league_id))]
    assert kinds.count("sync_error") == 1

    sync.run_sync(league_id, "scheduled")  # ESPN is back
    assert _status(league_id) == ("ok", None) and sync.retry_at(league_id) is None
    assert league_id not in sync.due_leagues(datetime.now(timezone.utc) + timedelta(minutes=30))  # hourly again


def test_retries_never_wait_longer_than_the_usual_interval(client, monkeypatch):
    user_id, _ = _user()
    league_id = _league(user_id)
    _quiet_sync(monkeypatch, _Flaky(down=99))
    for _ in range(7):  # 5, 10, 20, 40, then the league's hour
        before = datetime.now(timezone.utc)
        sync.run_sync(league_id, "scheduled")
    assert round((sync.retry_at(league_id) - before).total_seconds() / 60) == 60


def test_a_refresh_cut_off_when_the_app_closed_is_tried_again_when_it_opens(client, monkeypatch):
    user_id, _ = _user()
    league_id = _league(user_id)
    with SessionLocal() as db:  # as the engine's startup leaves a league that was mid-refresh
        league = db.get(League, league_id)
        league.last_synced_at = datetime.now(timezone.utc)
        league.last_sync_status, league.last_sync_error = "error", sync.INTERRUPTED
        db.commit()
    assert sync.retry_at(league_id) is None
    assert league_id in sync.due_leagues(outdated=True)  # the first check after the app starts
    assert league_id not in sync.due_leagues()  # later checks wait for the schedule, as before


def test_the_engine_refreshes_during_games_and_just_before_them_with_no_page_looking(client):
    # Only a page on screen used to refresh every few minutes during games: with Courtside minimized or
    # covered, the hourly schedule left 8:22 to 9:05 PM without a refresh in the middle of Friday's games.
    user_id, _ = _user()
    snap = make_snapshot()
    tip = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=2)
    snap.schedule.tipoffs = {snap.current_period: (tip, tip + timedelta(hours=2))}  # first and last tip-off
    league_id = _league(user_id, source="espn", snap=snap)

    def synced(at: datetime) -> None:
        with SessionLocal() as db:
            league = db.get(League, league_id)
            league.sync_interval_hours = 24.0  # so only the games make it due
            league.last_synced_at = at
            db.commit()

    synced(tip - timedelta(hours=3))
    assert league_id not in sync.due_leagues(tip - timedelta(minutes=20))
    assert league_id in sync.due_leagues(tip - timedelta(minutes=14))  # the odds going into the games
    synced(tip - timedelta(minutes=10))
    assert league_id not in sync.due_leagues(tip - timedelta(minutes=1))  # once is enough before tip-off
    assert league_id in sync.due_leagues(tip + timedelta(minutes=1))  # the games are on
    synced(tip + timedelta(hours=1))
    assert league_id not in sync.due_leagues(tip + timedelta(hours=1, minutes=2))
    assert league_id in sync.due_leagues(tip + timedelta(hours=1, minutes=3))
    # Every 3 minutes until the last game should be over (its tip-off plus 3 hours), then the league's interval.
    synced(tip + timedelta(hours=4, minutes=55))
    assert league_id in sync.due_leagues(tip + timedelta(hours=4, minutes=59))
    synced(tip + timedelta(hours=5))
    assert league_id not in sync.due_leagues(tip + timedelta(hours=5, minutes=10))


def test_a_league_still_on_yesterday_is_refreshed_before_tonights_games(client):
    # A league can refresh as rarely as every 48 hours, so its newest snapshot may be on yesterday. Looking only
    # at that day's games would miss tonight's altogether.
    user_id, _ = _user()
    snap = make_snapshot()
    tonight = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=6)
    yesterday = tonight - timedelta(days=1)
    snap.schedule.tipoffs = {snap.current_period: (yesterday, yesterday + timedelta(hours=2)),
                             snap.current_period + 1: (tonight, tonight + timedelta(hours=2))}
    espn, *others = (_league(user_id, source=s, snap=snap) for s in ("espn", "demo", "file", "flaim"))
    with SessionLocal() as db:
        for lid in (espn, *others):
            league = db.get(League, lid)
            league.sync_interval_hours = 48.0
            league.last_synced_at = yesterday + timedelta(hours=6)
        db.commit()
    assert espn not in sync.due_leagues(tonight - timedelta(minutes=20))
    assert espn in sync.due_leagues(tonight - timedelta(minutes=14))
    due = sync.due_leagues(tonight + timedelta(minutes=30))
    assert espn in due and not set(others) & set(due)  # nothing live to fetch for those


def test_nba_games_after_the_leagues_last_matchup_dont_refresh_it_every_few_minutes(client):
    user_id, _ = _user()
    snap = make_snapshot()
    last = max(d for week in snap.settings.matchup_periods.values() for d in week)
    tip = datetime.now(timezone.utc).replace(microsecond=0)
    snap.schedule.tipoffs = {last: (tip, tip), last + 1: (tip + timedelta(days=1), tip + timedelta(days=1))}
    league_id = _league(user_id, source="espn", snap=snap)
    with SessionLocal() as db:
        league = db.get(League, league_id)
        league.sync_interval_hours = 48.0
        league.last_synced_at = tip - timedelta(hours=1)
        db.commit()
    assert league_id in sync.due_leagues(tip + timedelta(minutes=30))  # the league's last night
    assert league_id not in sync.due_leagues(tip + timedelta(days=1, minutes=30))


def test_a_scheduled_refresh_leaves_a_league_a_page_is_already_refreshing(client, monkeypatch):
    # With three leagues due at once the third waits its turn, and its open page can start it meanwhile.
    league_id = _league(_user()[0])
    fetched = []

    class Counting(_Connector):
        def fetch_snapshot(self):
            fetched.append(1)
            return super().fetch_snapshot()

    monkeypatch.setattr(sync, "build_connector", lambda league: Counting())
    with SessionLocal() as db:
        db.get(League, league_id).last_sync_status = "running"
        db.commit()
    sync.run_sync(league_id, "scheduled")
    assert not fetched and _status(league_id)[0] == "running"
    sync.run_sync(league_id, "auto")  # the page's own: the route marked it running before it started
    sync.run_sync(league_id, "scheduled")  # its turn comes just after the page's refresh finished
    assert len(fetched) == 1 and _status(league_id)[0] == "ok"
    with SessionLocal() as db:
        db.get(League, league_id).last_synced_at -= timedelta(minutes=3)
        db.commit()
    sync.run_sync(league_id, "scheduled")
    assert len(fetched) == 2 and _status(league_id)[0] == "ok"


def test_the_league_says_when_a_failed_refresh_is_tried_again(client, monkeypatch):
    user_id, headers = _user()
    league_id = _league(user_id)
    events = _quiet_sync(monkeypatch, _Flaky(down=1))
    monkeypatch.setattr(get_settings(), "inline_sync", True)  # finish the refresh inside the request

    r = client.post(f"/api/leagues/{league_id}/sync?auto=true", headers=headers).json()
    assert r["status"] == "error" and r["retry_at"]
    meta = client.get(f"/api/leagues/{league_id}", headers=headers).json()["sync"]
    assert meta["retry_at"] == r["retry_at"]
    listed = {lg["id"]: lg for lg in client.get("/api/leagues", headers=headers).json()}
    assert listed[league_id]["retry_at"] == r["retry_at"]
    # The page refreshing old data on its own is "auto": its failure shows in the header, with no pop-up.
    assert [ev["reason"] for ev in events if ev["type"] == "sync_failed"] == ["auto"]

    r = client.post(f"/api/leagues/{league_id}/sync", headers=headers).json()  # the Refresh button
    assert r == {"status": "ok", "error": None, "retry_at": None}
    assert client.get(f"/api/leagues/{league_id}", headers=headers).json()["sync"]["retry_at"] is None


# ---- past weeks on the Matchups page ------------------------------------------------------------------


def test_past_weeks_show_their_final_scores(client):
    user_id, headers = _user()
    snap = make_snapshot()
    _start_week(snap, 3)
    for m in snap.matchups:
        if m.matchup_period == 1:
            m.home_score, m.away_score, m.winner = 1412.5, 1358.0, "HOME"
        elif m.matchup_period == 2:  # ESPN hasn't closed the week yet: the scores decide it
            m.home_score, m.away_score = 990.0, 1004.5
    league_id = _league(user_id, snap=snap)
    url = f"/api/leagues/{league_id}/matchups"

    wk = client.get(url, headers=headers).json()
    assert [(w["matchup_period"], w["is_final"], w["is_current"]) for w in wk["weeks"][:3]] == [
        (1, True, False), (2, True, False), (3, False, True)]
    assert wk["matchup_period"] == 3 and not wk["final"] and wk["matchups"]  # still opens on this week
    assert wk["weeks"][0]["start"] == snap.schedule.period_dates[snap.settings.matchup_periods[1][0]].isoformat()

    w1 = client.get(f"{url}?matchup_period=1", headers=headers).json()
    games = [m for m in snap.matchups if m.matchup_period == 1 and m.away_team_id is not None]
    assert w1["final"] and w1["matchups"] == [] and len(w1["results"]) == len(games)
    r = w1["results"][0]
    assert (r["home_id"], r["away_id"]) == (games[0].home_team_id, games[0].away_team_id)
    assert (r["home_score"], r["away_score"], r["winner"], r["consolation"]) == (1412.5, 1358.0, "HOME", False)
    assert r["home_name"] == snap.team(games[0].home_team_id).name
    w2 = client.get(f"{url}?matchup_period=2", headers=headers).json()
    assert {r["winner"] for r in w2["results"]} == {"AWAY"}


def test_once_the_season_is_over_the_page_opens_on_the_last_results(client):
    user_id, headers = _user()
    snap = make_snapshot()
    last = max(snap.settings.matchup_periods)
    _start_week(snap, last)
    snap.current_period = max(snap.settings.matchup_periods[last]) + 1
    league_id = _league(user_id, snap=snap)
    wk = client.get(f"/api/leagues/{league_id}/matchups", headers=headers).json()
    assert wk["final"] and wk["matchup_period"] == last  # it used to say "The fantasy season is over"
    assert all(w["is_final"] for w in wk["weeks"]) and len(wk["weeks"]) == len(snap.settings.matchup_periods)


def _espn_client(monkeypatch, handler) -> tuple[espn.EspnClient, list[float]]:
    slept: list[float] = []
    monkeypatch.setattr(espn.time, "sleep", slept.append)
    monkeypatch.setattr(espn._limiter, "wait", lambda: None)
    c = espn.EspnClient()
    c._http = httpx.Client(transport=httpx.MockTransport(handler))
    return c, slept


def test_espn_rides_out_a_connection_that_comes_back_within_half_a_minute(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) <= 4:  # Wi-Fi still coming back after the laptop woke
            raise httpx.ConnectError("getaddrinfo failed", request=request)
        return httpx.Response(200, json={"ok": True})

    c, slept = _espn_client(monkeypatch, handler)
    assert c.get("https://example.test/league") == {"ok": True}
    assert slept == [2.0, 4.0, 8.0, 16.0]  # 5 tries over 30 seconds (it was 4 over about 9)


def test_espn_says_plainly_why_it_couldnt_be_reached(monkeypatch):
    def offline(request):
        raise httpx.ConnectError("[Errno 11001] getaddrinfo failed", request=request)

    c, slept = _espn_client(monkeypatch, offline)
    with pytest.raises(ConnectorError, match=r"^Couldn't reach ESPN: no connection \(is the internet on\?\)\.$"):
        c.get("https://example.test/league")
    assert len(slept) == 4  # no wait after the last try

    c, _ = _espn_client(monkeypatch, lambda request: httpx.Response(503, headers={"Retry-After": "Wed, 21 Oct"}))
    with pytest.raises(ConnectorError, match=r"it had a problem on its end \(error 503\)"):
        c.get("https://example.test/league")


def test_espn_stops_retrying_slow_timeouts_after_90_seconds(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(espn.time, "monotonic", lambda: clock[0])

    def slow(request):
        clock[0] += 45  # each try waits out the whole timeout
        raise httpx.ReadTimeout("The read operation timed out", request=request)

    c, slept = _espn_client(monkeypatch, slow)
    with pytest.raises(ConnectorError, match="it took too long to answer"):
        c.get("https://example.test/league")
    assert slept == [2.0]  # two tries: a third would start past the 90 second budget


def test_a_bad_injury_report_or_news_feed_doesnt_stop_an_espn_refresh(monkeypatch):
    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def league(self, *args, **kwargs):
            return {"settings": {"name": "L"}, "teams": [], "schedule": [], "status": {}}

        def league_players(self, *args, **kwargs):
            return []

        def pro_schedule(self, season):
            return {"settings": {"proTeams": []}}

        def injuries(self):  # a return date that isn't a date
            return {"injuries": [{"injuries": [{"athlete": {"links": [{"href": "/id/7"}]},
                                                "details": {"returnDate": "next week"}}]}]}

        def news(self):  # ESPN sends a list where a headline's links used to be an object
            return {"articles": [{"id": 1, "headline": "x", "links": ["oops"]}]}

        def close(self):
            pass

    monkeypatch.setattr(espn, "EspnClient", Client)
    snap = espn.EspnConnector("1", 2027).fetch_snapshot()
    assert snap.source == "espn" and snap.news == []


# ---- the desktop engine answers only this computer ----------------------------------------------------


def test_the_local_engine_refuses_requests_addressed_to_another_host(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "local_mode", True)
    assert client.post("/api/auth/local").status_code == 200
    assert client.post("/api/auth/local", headers={"Host": "localhost:52714"}).status_code == 200
    # A web page that points its own domain at 127.0.0.1 (DNS rebinding) could read the sign-in token.
    r = client.post("/api/auth/local", headers={"Host": "rebind.example.com:52714"})
    assert r.status_code == 403 and "token" not in r.text
    assert client.get("/api/health", headers={"Host": "rebind.example.com"}).status_code == 403


def test_a_shared_server_answers_under_its_own_name(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "local_mode", False)
    assert client.get("/api/health", headers={"Host": "courtside.example.com"}).status_code == 200


# ---- smaller fixes ----------------------------------------------------------------------------------


def test_the_league_creator_cant_be_demoted(client):
    user_id, auth = _user()
    league_id = _league(user_id)
    r = client.patch(f"/api/leagues/{league_id}/members/{user_id}", json={"role": "member"}, headers=auth)
    assert r.status_code == 400
    assert client.patch(f"/api/leagues/{league_id}/members/{user_id}", json={"role": "owner"}, headers=auth).status_code == 200


def _members(client, league_id: str, auth: dict) -> list[int | None]:
    return [m["team_id"] for m in client.get(f"/api/leagues/{league_id}/members", headers=auth).json()]


def test_two_people_cant_claim_the_same_team_at_the_same_moment(client):
    people = [_user(f"Person {i}") for i in range(4)]
    league_id, owner = _league(people[0][0]), people[0][1]
    with SessionLocal() as db:
        db.add_all(LeagueMember(league_id=league_id, user_id=u, role="member") for u, _ in people[1:])
        db.commit()

    def slowly(session):  # time for everyone to have looked before the first is saved
        clock.sleep(0.05)

    event.listen(SessionLocal, "before_commit", slowly)
    try:
        with ThreadPoolExecutor(len(people)) as pool:
            answers = list(pool.map(lambda who: client.post(f"/api/leagues/{league_id}/members/me/team", json={"team_id": 2},
                                                            headers=who[1]).status_code, people))
    finally:
        event.remove(SessionLocal, "before_commit", slowly)
    assert sorted(answers) == [200, 409, 409, 409]
    assert sorted(_members(client, league_id, owner), key=str) == [2, None, None, None]


def test_a_team_that_isnt_in_the_league_cant_be_claimed(client):
    owner_id, owner = _user("Owner")
    member_id, member = _user("Member")
    league_id = _league(owner_id)
    code = client.post(f"/api/leagues/{league_id}/invites", json={}, headers=owner).json()["code"]
    assert client.post(f"/api/invites/{code}/accept", json={"team_id": 99}, headers=member).status_code == 200  # in, with no team
    assert client.post(f"/api/leagues/{league_id}/members/me/team", json={"team_id": 99}, headers=member).status_code == 404
    assert client.patch(f"/api/leagues/{league_id}/members/{member_id}", json={"team_id": 99}, headers=owner).status_code == 404
    assert _members(client, league_id, owner) == [None, None]
    assert client.patch(f"/api/leagues/{league_id}/members/{member_id}", json={"team_id": 2}, headers=owner).status_code == 200
    assert _members(client, league_id, owner) == [None, 2]


def _with_a_member(client, source: str = "demo") -> tuple[str, dict, dict, str]:
    """A league with an owner and one member, both without a team: its id, their sign-ins and the member's id."""
    (owner_id, owner), (member_id, member) = _user("Owner"), _user("Member")
    league_id = _league(owner_id, source)
    with SessionLocal() as db:
        db.add(LeagueMember(league_id=league_id, user_id=member_id, role="member"))
        db.commit()
    return league_id, owner, member, member_id


def test_the_owner_can_take_a_members_team_away(client):
    league_id, owner, _, member_id = _with_a_member(client)
    url = f"/api/leagues/{league_id}/members/{member_id}"
    for body, team in (({"team_id": 2}, 2), ({"role": "member"}, 2), ({"team_id": None}, None)):  # only "team_id" moves it
        assert client.patch(url, json=body, headers=owner).status_code == 200
        assert _members(client, league_id, owner) == [None, team]


def test_giving_away_a_team_its_holder_claimed_a_moment_ago(client, monkeypatch):
    league_id, owner, _, member_id = _with_a_member(client)
    is_team = leagues_router._is_team

    def meanwhile(*args):  # the owner claims it in another window, after this request has read who has which team
        with SessionLocal() as db:
            db.scalar(select(LeagueMember).where(LeagueMember.league_id == league_id, LeagueMember.role == "owner")).team_id = 2
            db.commit()
        return is_team(*args)

    monkeypatch.setattr(leagues_router, "_is_team", meanwhile)
    r = client.patch(f"/api/leagues/{league_id}/members/{member_id}", json={"team_id": 2}, headers=owner)
    assert r.status_code == 200 and _members(client, league_id, owner) == [None, 2]


def test_a_league_code_doesnt_give_out_a_team_somebody_has(client):
    league_id, owner, member, _ = _with_a_member(client, "espn")
    code = leagues_router._pack_code(SharedLeague(source="espn", name="Test", season=2027, espn=EspnConfig(league_id="1"),
                                                  team_id=2))
    assert client.post(f"/api/leagues/{league_id}/members/me/team", json={"team_id": 2}, headers=owner).status_code == 200
    r = client.post("/api/join-code", json={"code": code}, headers=member)
    assert r.status_code == 201 and r.json()["id"] == league_id  # they're in it already, so it only opens
    assert _members(client, league_id, owner) == [2, None]


def test_a_refresh_and_a_claim_cant_both_give_out_a_team(client, monkeypatch):
    """Matching the ESPN login to its team is a claim like any other."""
    snap = make_snapshot()
    snap.teams[1].owner_ids = ["{ABCDEF12}"]

    def matched(league_id: str, before_saving=lambda: None) -> None:
        with SessionLocal() as db:
            lg = db.get(League, league_id)
            lg.connector_config = encrypt_json({"league_id": "1", "espn_s2": "x", "swid": "{ABCDEF12}"})
            db.commit()
            sync.claim_own_team(db, lg, snap)
            before_saving()
            db.commit()

    league_id, owner, member, _ = _with_a_member(client, "espn")
    url = f"/api/leagues/{league_id}/members/me/team"
    with ThreadPoolExecutor(1) as pool:
        claims = []

        def claim():
            claims.append(pool.submit(client.post, url, json={"team_id": 2}, headers=member))
            clock.sleep(0.3)  # long enough to have looked

        matched(league_id, claim)
        assert claims[0].result().status_code == 409
    assert _members(client, league_id, owner) == [2, None]

    league_id, owner, _, _ = _with_a_member(client, "espn")
    look = sync.claimed_by_another

    def meanwhile(*args):  # the owner picks another team while the refresh is looking
        client.post(f"/api/leagues/{league_id}/members/me/team", json={"team_id": 3}, headers=owner)
        return look(*args)

    monkeypatch.setattr(sync, "claimed_by_another", meanwhile)
    matched(league_id)
    assert _members(client, league_id, owner) == [3, None]


def test_a_clash_doesnt_write_what_was_saved_to_the_log(caplog):
    said = Exception('duplicate key value violates unique constraint "users_email_key"\nDETAIL:  Key (email)=(me@example.com) exists.')
    request = Request({"type": "http", "method": "POST", "path": "/api/auth/register", "headers": []})
    assert asyncio.run(saved_at_once(request, IntegrityError("INSERT", {}, said))).status_code == 409
    assert "users_email_key" in caplog.text and "me@example.com" not in caplog.text


def test_adjusting_a_player_somebody_else_just_adjusted_says_so(client):
    user_id, auth = _user()
    league_id = _league(user_id)

    def first(session, *_):  # someone else's save lands after this one has looked and before it's written
        with SessionLocal() as db:
            db.add(PlayerOverrideRow(league_id=league_id, player_id="1", minutes_pct=0.05, note="theirs", created_by=user_id))
            db.commit()

    event.listen(SessionLocal, "before_flush", first, once=True)
    url = f"/api/leagues/{league_id}/players/1/override"
    r = client.put(url, json={"minutes_pct": 0.1, "note": "mine"}, headers=auth)
    assert r.status_code == 409 and "same moment" in r.json()["detail"]
    assert client.put(url, json={"minutes_pct": 0.1, "note": "mine"}, headers=auth).status_code == 200
    assert client.get(f"/api/leagues/{league_id}/players/1", headers=auth).json()["override"]["note"] == "mine"


def test_trade_suggestions_refuse_a_partner_outside_the_league(client):
    user_id, auth = _user()
    league_id = _league(user_id)
    for partner in (99, 1):  # no such team; the team itself
        r = client.get(f"/api/leagues/{league_id}/trades/suggestions", params={"team_id": 1, "partner_id": partner},
                       headers=auth)
        assert r.status_code == 422


def test_a_league_file_keeps_its_schedule_settings_and_says_what_is_wrong():
    spec = parse_upload("league.json", json.dumps({
        "teams": [{"name": "A", "players": ["Nikola Jokic"]}, {"name": "B", "players": [{"name": "Luka Doncic"}]}],
        "regular_season_matchups": 18, "playoff_teams": 6, "playoff_round_weeks": [1, 1, 2],
        "records": {"A": {"wins": 3, "losses": 1}},
    }).encode())
    assert spec["regular_season_matchups"] == 18 and spec["playoff_teams"] == 6
    assert spec["playoff_round_weeks"] == [1, 1, 2] and spec["records"]["A"]["wins"] == 3
    assert [p["name"] for t in spec["teams"] for p in t["players"]] == ["Nikola Jokic", "Luka Doncic"]
    for teams in (["Team A"], [{"name": "A", "players": "Jokic"}], [{"name": "A", "players": [{}]}]):
        with pytest.raises(ConnectorError):
            parse_upload("league.json", json.dumps({"teams": teams}).encode())


# ---- a member's word on an injury --------------------------------------------------------------------


@pytest.mark.parametrize("clock,later", [(time(17), 0), (time(20), 1), (time(23, 30), 1)])
def test_a_game_already_under_way_isnt_one_he_misses(clock, later):
    """He gets hurt tonight and is marked out tonight: the games to miss start with his team's next one."""
    snap = make_snapshot()
    team = snap.players["1"].pro_team
    day = next(d for d, teams in sorted(snap.schedule.games.items()) if team in teams)
    on = lambda t: datetime.combine(snap.schedule.period_dates[day], t, EASTERN)  # noqa: E731
    snap.schedule.team_tips = {day: {team: on(time(19, 30))}}
    assert _counts_from(snap, "1", on(clock).astimezone(timezone.utc)) == day + later


def test_games_out_count_down_and_saving_again_goes_on_from_there(client):
    snap = make_snapshot()
    today = datetime.now(EASTERN).date()
    snap.schedule.period_dates = {d: today + timedelta(days=d - 20) for d in snap.schedule.period_dates}
    snap.current_period, snap.current_matchup_period = 20, 3
    user_id, auth = _user()
    league_id = _league(user_id, snap=snap)
    url = f"/api/leagues/{league_id}/players/1"

    def saved(**body) -> None:
        assert client.put(f"{url}/override", json=body, headers=auth).status_code == 200

    def shown() -> int | None:
        return client.get(url, headers=auth).json()["override"]["out_games"]

    saved(out_games=6)
    assert shown() == 6
    with SessionLocal() as db:  # as if it had been saved five days ago
        row = db.scalar(select(PlayerOverrideRow).where(PlayerOverrideRow.league_id == league_id))
        row.updated_at = datetime.now(timezone.utc) - timedelta(days=5)
        db.commit()
    left = 6 - snap.schedule.team_games_between(snap.players["1"].pro_team, 15, 19)
    assert 0 < left < 6 and shown() == left
    # The page sends back the number it shows, so a new note doesn't start the count over.
    saved(out_games=left, note="Still in a walking boot.")
    assert shown() == left
    assert client.get(url, headers=auth).json()["games_out"] == left


# ---- finding a player by name ------------------------------------------------------------------------


@pytest.mark.parametrize("typed,name", [
    ("jokic", "Nikola Joki\u0107"), ("Joki\u0107", "Nikola Joki\u0107"), ("deaaron", "De'Aaron Fox"),
    ("de\u2019aaron f", "De'Aaron Fox"), ("karl anthony", "Karl-Anthony Towns"), ("pj wash", "P.J. Washington"),
])
def test_a_name_can_be_typed_the_easy_way(client, typed, name):
    snap = make_snapshot()
    for pid, full in zip(("1", "2", "3", "4"), ("Nikola Joki\u0107", "De'Aaron Fox", "Karl-Anthony Towns", "P.J. Washington")):
        snap.players[pid].name = full
    user_id, auth = _user()
    r = client.get(f"/api/leagues/{_league(user_id, snap=snap)}/players", params={"q": typed}, headers=auth)
    assert [p["name"] for p in r.json()["players"]] == [name]


# ---- after the trade deadline ------------------------------------------------------------------------


@pytest.mark.parametrize("days,closed", [(1, False), (-1, True)])
def test_the_trade_finders_say_when_the_deadline_has_passed(client, days, closed):
    snap = make_snapshot()
    snap.fetched_at = datetime(2027, 2, 1, tzinfo=timezone.utc)
    snap.settings.trade_deadline = snap.fetched_at + timedelta(days=days)
    user_id, auth = _user()
    base = f"/api/leagues/{_league(user_id, snap=snap)}/trades"
    for path in ("suggestions?team_id=1&sizes=1-1", "offers?team_id=1&target=9&give=1", "asks?team_id=1&player=1&get=1",
                 "three-team?team_id=1"):
        assert client.get(f"{base}/{path}", headers=auth).json()["closed"] is closed, path
    body = {"team_a": 1, "team_b": 2, "a_gives": ["1"], "b_gives": ["9"]}
    assert client.post(f"{base}/evaluate", json=body, headers=auth).json()["closed"] is closed


# ---- scoring edited while a refresh is running -------------------------------------------------------


def test_scoring_saved_during_a_refresh_is_kept(client, monkeypatch):
    user_id, auth = _user()
    league_id = _league(user_id)

    class _Slow(_Connector):
        def fetch_snapshot(self):  # the owner saves new scoring while the league downloads
            body = {"kind": "points", "points": {"PTS": 3}}
            assert client.put(f"/api/leagues/{league_id}/settings", json=body, headers=auth).status_code == 200
            return super().fetch_snapshot()

    _quiet_sync(monkeypatch, _Slow())
    sync.run_sync(league_id)
    assert _status(league_id)[0] == "ok"
    assert _scoring(league_id) == {"PTS": 3.0}


def _scoring(league_id: str) -> dict:
    with SessionLocal() as db:
        return unpack_snapshot(latest_snapshot_row(db, league_id).data).settings.scoring.points


@pytest.mark.parametrize("source", ["demo", "file"])
def test_scoring_saved_during_a_refreshs_last_downloads_is_kept(client, monkeypatch, source):
    user_id, auth = _user()
    league_id = _league(user_id, source=source)
    _quiet_sync(monkeypatch, _Connector())

    def tracking(*_args, **_kwargs):  # downloaded after the league itself
        body = {"kind": "points", "points": {"PTS": 4.5}}
        assert client.put(f"/api/leagues/{league_id}/settings", json=body, headers=auth).status_code == 200

    monkeypatch.setattr(sync, "attach_tracking", tracking)
    sync.run_sync(league_id)
    assert _status(league_id)[0] == "ok" and _scoring(league_id) == {"PTS": 4.5}


def test_scoring_edited_in_a_league_from_a_full_file_stays(client, monkeypatch):
    """The file holds a whole league, with its own scoring, which came back with every refresh."""
    user_id, auth = _user()
    spec = {"snapshot": json.loads(make_snapshot().model_dump_json())}
    league_id = _league(user_id, source="file")
    with SessionLocal() as db:
        db.get(League, league_id).connector_config = encrypt_json({"spec": spec})
        db.commit()
        connector = sync.build_connector(db.get(League, league_id))
    body = {"kind": "points", "points": {"PTS": 2}, "roster_slots": {"PG": 1, "UT": 3, "BE": 3, "IR": 1}}
    assert client.put(f"/api/leagues/{league_id}/settings", json=body, headers=auth).status_code == 200
    _quiet_sync(monkeypatch, connector)
    sync.run_sync(league_id)
    assert _status(league_id)[0] == "ok" and _scoring(league_id) == {"PTS": 2.0}
    with SessionLocal() as db:
        assert unpack_snapshot(latest_snapshot_row(db, league_id).data).settings.roster_slots == body["roster_slots"]


def test_pickups_for_a_matchup_leave_out_the_players_unchecked(client):
    """The odds changed when a player was unchecked, but the pickups below them stayed as if he played."""
    snap = make_snapshot()
    user_id, auth = _user()
    league_id = _league(user_id, snap=snap)
    url = f"/api/leagues/{league_id}/matchups/simulate"
    out = [e.player_id for e in snap.team(1).roster[:4]]
    with SessionLocal() as db:
        ctx = get_analysis(db, db.get(League, league_id)).ctx

    def shown(exclude: list[str]) -> list[tuple[str, float]]:
        body = {"team_a": 1, "team_b": 2, "matchup_period": 2, "exclude": exclude}
        r = client.post(url, json=body, headers=auth).json()
        return [(m["add"], round(m["win_prob_gain"], 9)) for m in r["teams"][0]["opportunities"]]

    moves = lambda **kw: [(m["add"], round(m["win_prob_gain"], 9)) for m in streaming_moves(  # noqa: E731
        ctx, 1, limit=3, mp=2, opponent=2, plan=False, **kw)["moves"]]
    assert shown([]) == moves() and shown(out) == moves(sits=out) and shown(out) != shown([])
    days = ctx.matchup_days(2)
    rest = [p for p in ctx.team_roster(1) if p not in out]
    assert ctx.project_window(ctx.team_roster(1), days, sits=out).mean == pytest.approx(ctx.project_window(rest, days).mean)
