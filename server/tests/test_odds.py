"""Win odds saved at each refresh and read back day by day (app/services/odds.py)."""

from __future__ import annotations

import uuid
from datetime import datetime, time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import SessionLocal, init_db
from app.main import app
from app.orm import League, LeagueMember, MatchupOdds, Snapshot, User
from app.security import create_token, encrypt_json
from app.services import sync
from app.services.analysis import get_analysis, pack_snapshot
from app.services.odds import _aware, odds_history, record_odds
from factories import make_snapshot
from fbb.xfp import EASTERN


@pytest.fixture(scope="module", autouse=True)
def tables():
    init_db()


@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
        yield c


def _user() -> tuple[str, dict]:
    with SessionLocal() as db:
        user = User(email=f"{uuid.uuid4().hex}@example.com", display_name="Owner", password_hash="!")
        db.add(user)
        db.commit()
        return user.id, {"Authorization": f"Bearer {create_token(user.id)}"}


def _league(owner_id: str) -> str:
    with SessionLocal() as db:
        league = League(name="Test", season=2027, source="demo", owner_id=owner_id, last_sync_status="ok",
                        connector_config=encrypt_json({"league_id": "1"}))
        db.add(league)
        db.flush()
        db.add(LeagueMember(league_id=league.id, user_id=owner_id, role="owner"))
        db.commit()
        return league.id


def _week(mp: int, day: int, at: time, home: float = 0.0, away: float = 0.0):
    """The test league on day ``day`` (0-based) of matchup period ``mp``, fetched at ``at`` US Eastern."""
    snap = make_snapshot()
    snap.current_matchup_period = mp
    snap.current_period = snap.settings.matchup_periods[mp][day]
    snap.fetched_at = datetime.combine(snap.schedule.period_dates[snap.current_period], at, EASTERN)
    for m in snap.matchups:
        if m.matchup_period == mp:
            m.home_score, m.away_score = home, away
    return snap


def _record(league_id: str, snap) -> int:
    with SessionLocal() as db:
        db.add(Snapshot(league_id=league_id, source="demo", data=pack_snapshot(snap)))
        db.commit()
        n = record_odds(db, db.get(League, league_id))
        db.commit()
        return n


def _history(league_id: str, mp: int, a: int, b: int) -> dict:
    with SessionLocal() as db:
        analysis = get_analysis(db, db.get(League, league_id))
        return odds_history(db, league_id, analysis.ctx, mp, a, b)


def _rows(league_id: str) -> list[MatchupOdds]:
    with SessionLocal() as db:
        return db.scalars(select(MatchupOdds).where(MatchupOdds.league_id == league_id)
                          .order_by(MatchupOdds.recorded_at)).all()


def test_each_refresh_saves_every_matchup_and_the_days_read_them_back():
    league_id = _league(_user()[0])
    snap = _week(2, 0, time(10))
    pair = next(m for m in snap.matchups if m.matchup_period == 2)
    assert _record(league_id, snap) == 2  # 4 teams, 2 matchups
    assert _record(league_id, _week(2, 1, time(10), home=210.0, away=150.0)) == 2
    assert _record(league_id, _week(2, 1, time(21), home=260.0, away=230.0)) == 2  # during day 2's games

    h = _history(league_id, 2, pair.home_team_id, pair.away_team_id)
    assert h["scheduled"] and h["result"] is None and len(h["points"]) == 3
    # Only days played so far, each with the last odds saved before its first tip-off.
    assert [d["period"] for d in h["days"]] == snap.settings.matchup_periods[2][:2]
    first, second = (d["odds"] for d in h["days"])
    assert first["at"] == h["points"][0]["at"] and (first["a_score"], first["b_score"]) == (0, 0)
    assert second["at"] == h["points"][1]["at"] and (second["a_score"], second["b_score"]) == (210, 150)
    assert all(abs(p["a_win"] + p["b_win"] + p["tie"] - 1) < 1e-9 for p in h["points"])
    assert h["start"].startswith(snap.schedule.period_dates[snap.settings.matchup_periods[2][0]].isoformat())

    # The same matchup from the other side: the odds and scores swap.
    flipped = _history(league_id, 2, pair.away_team_id, pair.home_team_id)
    assert [p["a_win"] for p in flipped["points"]] == [p["b_win"] for p in h["points"]]
    assert flipped["days"][1]["odds"]["a_score"] == 150


def test_teams_that_dont_meet_that_week_have_nothing_saved():
    league_id = _league(_user()[0])
    snap = _week(2, 0, time(10))
    _record(league_id, snap)
    pair = next(m for m in snap.matchups if m.matchup_period == 2)
    other = next(t.id for t in snap.teams if t.id not in (pair.home_team_id, pair.away_team_id))
    h = _history(league_id, 2, pair.home_team_id, other)
    assert not h["scheduled"] and h["points"] == [] and h["days"] == []


def _times(league_id: str) -> list[time]:
    return sorted({_aware(r.recorded_at).astimezone(EASTERN).time() for r in _rows(league_id)})


def test_refreshes_every_few_minutes_keep_about_one_reading_every_10_minutes():
    # Each refresh used to replace any reading from the last 10 minutes, so a run of refreshes 3 to 7 minutes
    # apart kept only its last: Friday's 8:00, 8:05, 8:12 and 8:15 PM odds were all gone by 8:22.
    league_id = _league(_user()[0])
    for minute in (20, 23, 26, 29, 32, 35):  # during the games (19:00 without a schedule time)
        _record(league_id, _week(2, 1, time(19, minute)))
    assert _times(league_id) == [time(19, 20), time(19, 32), time(19, 35)]
    assert len(_rows(league_id)) == 6  # both matchups each time


def test_the_odds_going_into_the_games_are_never_replaced_by_odds_during_them():
    league_id = _league(_user()[0])
    for at in (time(18, 50), time(18, 55), time(19, 5)):  # the first tip-off is 19:00 without a schedule time
        _record(league_id, _week(2, 1, at))
    assert _times(league_id) == [time(18, 50), time(18, 55), time(19, 5)]  # 18:55 stays: that day's odds going in
    snap = _week(2, 1, time(19, 5))
    pair = next(m for m in snap.matchups if m.matchup_period == 2)
    going_in = _history(league_id, 2, pair.home_team_id, pair.away_team_id)["days"][1]["odds"]
    assert _aware(datetime.fromisoformat(going_in["at"])).astimezone(EASTERN).time() == time(18, 55)


def test_a_day_first_refreshed_after_tip_off_says_so():
    league_id = _league(_user()[0])
    _record(league_id, _week(2, 0, time(10)))  # day 1, before its games
    late = _week(2, 2, time(20, 30))  # Courtside closed for day 2, opened during day 3's games
    _record(league_id, late)
    pair = next(m for m in late.matchups if m.matchup_period == 2)
    first, closed, opened = _history(league_id, 2, pair.home_team_id, pair.away_team_id)["days"]
    assert first["odds"] is not None and first["after_tip"] is None
    assert closed["odds"] is None and closed["after_tip"] is None
    assert opened["odds"] is None and opened["after_tip"]["period"] == late.current_period


def test_a_finished_week_shows_every_day_and_the_result():
    league_id = _league(_user()[0])
    _record(league_id, _week(1, 0, time(9)))
    done = _week(2, 0, time(9))
    m = next(m for m in done.matchups if m.matchup_period == 1)
    m.home_score, m.away_score, m.winner = 1167.0, 1237.0, "AWAY"
    _record(league_id, done)
    h = _history(league_id, 1, m.away_team_id, m.home_team_id)
    assert h["result"] == {"a_score": 1237.0, "b_score": 1167.0, "winner": "A"}
    days = [d for d in done.settings.matchup_periods[1] if done.schedule.games.get(d)]
    assert [d["period"] for d in h["days"]] == days
    assert h["days"][0]["odds"] is not None and all(d["odds"] is None for d in h["days"][1:])
    # Week 2's refresh saved nothing for week 1, which was over.
    assert len(h["points"]) == 1


def test_a_weeks_last_day_also_saves_next_weeks_preview():
    league_id = _league(_user()[0])
    _record(league_id, _week(2, -1, time(10)))
    assert {r.matchup_period for r in _rows(league_id)} == {2, 3}


def test_the_odds_endpoint(client):
    owner_id, headers = _user()
    league_id = _league(owner_id)
    snap = _week(2, 0, time(10))
    _record(league_id, snap)
    pair = next(m for m in snap.matchups if m.matchup_period == 2)
    r = client.get(f"/api/leagues/{league_id}/matchups/odds",
                   params={"matchup_period": 2, "team_a": pair.home_team_id, "team_b": pair.away_team_id}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["scheduled"] and len(r.json()["points"]) == 1
    missing = client.get(f"/api/leagues/{league_id}/matchups/odds",
                         params={"matchup_period": 2, "team_a": pair.home_team_id, "team_b": 99}, headers=headers)
    assert missing.status_code == 404


def test_a_refresh_saves_the_weeks_odds(monkeypatch):
    league_id = _league(_user()[0])

    class Connector:
        def fetch_snapshot(self):
            return _week(2, 2, time(11))

    monkeypatch.setattr(sync, "build_connector", lambda league: Connector())
    monkeypatch.setattr(sync, "fetch_missing_bios", lambda *a, **k: 0)
    monkeypatch.setattr(sync, "attach_tracking", lambda *a, **k: 0)
    sync.run_sync(league_id)
    with SessionLocal() as db:
        assert db.get(League, league_id).last_sync_status == "ok"
    rows = _rows(league_id)
    assert len(rows) == 2 and all(0 <= r.home_win <= 1 for r in rows)


def test_a_failure_saving_odds_doesnt_fail_the_refresh(monkeypatch):
    league_id = _league(_user()[0])

    class Connector:
        def fetch_snapshot(self):
            return _week(2, 2, time(11))

    def broken(*a, **k):
        raise RuntimeError("simulator blew up")

    monkeypatch.setattr(sync, "build_connector", lambda league: Connector())
    monkeypatch.setattr(sync, "fetch_missing_bios", lambda *a, **k: 0)
    monkeypatch.setattr(sync, "attach_tracking", lambda *a, **k: 0)
    monkeypatch.setattr(sync, "record_odds", broken)
    sync.run_sync(league_id)
    with SessionLocal() as db:
        assert db.get(League, league_id).last_sync_status == "ok"
    assert _rows(league_id) == []
