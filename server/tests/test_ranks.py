"""Power rankings saved on each scoring day and read back to show who moved (app/services/ranks.py)."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal, init_db
from app.main import app
from app.orm import League, LeagueMember, Snapshot, User
from app.security import create_token, encrypt_json
from app.services import ranks
from app.services.analysis import LeagueAnalysis, pack_snapshot
from factories import make_snapshot


@pytest.fixture(scope="module")
def client():
    init_db()
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
        yield c


def _league() -> tuple[str, dict]:
    with SessionLocal() as db:
        user = User(email=f"{uuid.uuid4().hex}@example.com", display_name="Owner", password_hash="!")
        db.add(user)
        db.flush()
        league = League(name="Test", season=2027, source="demo", owner_id=user.id, last_sync_status="ok",
                        connector_config=encrypt_json({"league_id": "1"}))
        db.add(league)
        db.flush()
        db.add(LeagueMember(league_id=league.id, user_id=user.id, role="owner"))
        db.commit()
        return league.id, {"Authorization": f"Bearer {create_token(user.id)}"}


def _on(day: int, best: str = "1"):
    """The test league on a scoring day, with one player far ahead of everyone."""
    snap = make_snapshot()
    snap.current_period = day
    snap.current_matchup_period = next(mp for mp, days in snap.settings.matchup_periods.items() if day in days)
    for line in snap.players[best].history:
        line.stats = {k: v * 4 for k, v in line.stats.items()}
    return snap


def _refresh(league_id: str, snap) -> int:
    with SessionLocal() as db:
        db.add(Snapshot(league_id=league_id, source="demo", data=pack_snapshot(snap)))
        db.commit()
        saved = ranks.record_ranks(db, db.get(League, league_id))
        db.commit()
        return saved


def _changes(league_id: str, snap) -> dict[int, dict]:
    with SessionLocal() as db:
        return ranks.rank_changes(db, league_id, snap)


def test_teams_are_compared_with_their_rank_a_week_before(client):
    league_id, auth = _league()
    snaps = {15: _on(15, best="1"), 17: _on(17, best="9"), 24: _on(24, best="17")}
    ranked = {day: {t.team_id: t.rank for t in LeagueAnalysis(f"day-{day}", 1, snap).strength()} for day, snap in snaps.items()}
    assert [min(r, key=r.get) for r in ranked.values()] == [1, 2, 3]  # another team leads each time
    # The oldest day saved until there's a week of them, then the last one at least a week old.
    for day, against in ((15, None), (17, 15), (24, 17)):
        assert _refresh(league_id, snaps[day]) == 4
        assert _refresh(league_id, snaps[day]) == 0  # only a day's first refresh is kept
        before = _changes(league_id, snaps[day])
        assert {t: b["rank"] for t, b in before.items()} == ranked.get(against, {})
        assert {b["days_ago"] for b in before.values()} == ({day - against} if against else set())
    rows = client.get(f"/api/leagues/{league_id}/rankings", headers=auth).json()["teams"]
    assert {r["team_id"]: (r["rank"], r["previous"]["rank"]) for r in rows} == {t: (ranked[24][t], ranked[17][t]) for t in ranked[24]}


def test_a_new_ranking_formula_or_season_starts_its_own_history(client, monkeypatch):
    league_id, _ = _league()
    _refresh(league_id, _on(15))
    later = _on(17)
    assert _changes(league_id, later)
    later.settings.season += 1
    assert _changes(league_id, later) == {}
    later.settings.season -= 1
    monkeypatch.setattr(ranks, "RANKING_METHOD", ranks.RANKING_METHOD + 1)
    assert _changes(league_id, later) == {}
    assert _refresh(league_id, later) == 4 and _changes(league_id, later) == {}  # today's own isn't one to compare with
