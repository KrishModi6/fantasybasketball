"""The 7.4 rules: streamers stay out of rest-of-season numbers, absences move teammates by position, and what
ESPN's settings mean for the numbers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import fbb.context as C
import fbb.improve as I
import fbb.xfp as X
from factories import make_line, make_snapshot
from fbb.connectors.base import ConnectorError
from fbb.connectors.espn import parse_settings, parse_teams
from fbb.context import AnalysisContext
from fbb.improve import _room, _swap, add_drop_moves, lineup_plan, streaming_moves, week_opponent
from fbb.matchup_sim import MatchupSimulator
from fbb.models import LeagueSnapshot, RosterEntry, ScoringSettings
from fbb.projections import ProjectionEngine
from fbb.rosters import (FA_SKIP, SeasonRoster, ir_stash, next_matchup_day, pickup_pool, season_roster, season_window,
                         season_windows)
from fbb.strength import AllPlay, MatchupModel, league_strength, simulate_season
from fbb.trades import TradeEvaluator, trades_closed

NINE_CAT = ["FG%", "FT%", "3PM", "REB", "AST", "STL", "BLK", "TO", "PTS"]


def context(snap) -> AnalysisContext:
    return AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())


def hold(snap, team_id: int, out: str | None, new: str) -> None:
    """Team ``team_id`` drops ``out`` and picks ``new`` up."""
    team = snap.team(team_id)
    entry = next(e for e in team.roster if e.player_id == out)
    entry.player_id = new
    snap.players[out].fantasy_team_id = None
    snap.players[new].fantasy_team_id = team_id


# -- streamers ----------------------------------------------------------------------------------------

def _with_streamer(which: int) -> tuple[AnalysisContext, str]:
    """A league whose first team holds its ``which``-th worst free agent in the spot of its weakest player."""
    snap = make_snapshot()
    ctx = context(snap)
    weakest = min(ctx.team_roster(1), key=ctx.ros_value)
    streamer = sorted((p.id for p in snap.free_agents()), key=ctx.ros_value)[which]
    hold(snap, 1, weakest, streamer)
    snap.players.pop(weakest)  # out of the pool, so both leagues have the same free agents to pick from
    return context(snap), streamer


def test_who_a_team_streams_doesnt_move_its_rest_of_season():
    (one, a), (two, b) = _with_streamer(0), _with_streamer(1)
    assert a != b
    first, second = season_windows(one)[1], season_windows(two)[1]
    later = [mp for mp in first.by_mp if mp > 1]
    assert later and [first.by_mp[mp] for mp in later] == [pytest.approx(second.by_mp[mp]) for mp in later]
    # Rostered as they are to April, the two streamers would have moved it.
    as_is = [ctx.project_window(ctx.team_roster(1), team_id=1).by_mp for ctx in (one, two)]
    assert any(abs(as_is[0][mp][0] - as_is[1][mp][0]) > 1 for mp in later)


def test_a_streamer_still_counts_in_this_weeks_matchup():
    ctx, streamer = _with_streamer(0)
    r = season_roster(ctx, 1, ctx.team_roster(1))
    assert r.leaves[streamer] == next_matchup_day(ctx)
    assert streamer in r.roster
    now, as_is = season_windows(ctx)[1], ctx.project_window(ctx.team_roster(1), team_id=1)
    assert now.by_mp[1] == pytest.approx(as_is.by_mp[1])


def test_only_as_many_injured_players_as_ir_slots_hold_no_spot():
    snap = make_snapshot(injured={"1": "OUT", "2": "OUT", "3": "OUT"})
    proj = ProjectionEngine(snap, model=None).project_all()
    for pid, games in (("1", 5), ("2", 30), ("3", 3)):
        snap.players[pid].positions = ["SF"]  # like every free agent in the test league
        proj[pid].games_out = games
        proj[pid].availability = 0.1  # worth less than a pickup even when back
    proj["2"].availability = 1.0
    ctx = AnalysisContext(snap, proj)
    start, pickup = next_matchup_day(ctx), pickup_pool(ctx)[0]
    roster = ctx.team_roster(1)
    assert snap.settings.roster_slots["IR"] == 1
    # The long absence of a player worth having back is what the one slot is for.
    assert ir_stash(ctx, 1, roster, start, pickup) == {"2"}
    counted = {p for p, _ in season_roster(ctx, 1, roster).spots}
    assert {"1", "3"} <= counted and "2" not in counted
    snap.team(1).roster[0].slot = "IR"  # whoever is in it already keeps it
    assert ir_stash(AnalysisContext(snap, proj), 1, roster, start, pickup) == {"1"}


def test_an_ir_slot_goes_to_the_absence_a_pickup_would_fill_the_longest():
    """Both are worth more than a pickup, so the one who's back soon costs less on the bench, however good he is."""
    snap = make_snapshot(injured={"1": "OUT", "2": "OUT"})
    for pid, day in (("1", 12), ("2", 40)):
        snap.players[pid].expected_return = snap.schedule.period_dates[day]
    ctx = context(snap)
    ctx.value_pg.update({"1": 60.0, "2": 40.0})
    ctx._ros_value.clear()
    start, pickup, roster = next_matchup_day(ctx), pickup_pool(ctx)[0], ctx.team_roster(1)
    assert ctx.ros_value("1") > ctx.ros_value("2") > ctx.ros_value(pickup)
    assert ir_stash(ctx, 1, roster, start, pickup) == {"2"}
    snap.settings.roster_slots["IR"], snap.team(1).roster[2].slot = 2, "IR"
    assert ir_stash(ctx, 1, roster, start, pickup) == {"2", "3"}  # one slot is Player 3's
    assert ir_stash(ctx, 1, [p for p in roster if p != "3"], start, pickup) == {"1", "2"}  # until he's traded away


@pytest.mark.parametrize("categories", [False, True])
def test_a_later_weeks_pickups_start_from_the_odds_the_matchup_page_shows(categories):
    snap = make_snapshot()
    if categories:
        snap.settings.scoring = ScoringSettings(kind="categories", categories=NINE_CAT)
    snap.team(1).roster.pop()  # an open spot, which counts as a typical pickup from the next matchup on
    ctx = context(snap)
    settled = season_roster(ctx, 1, ctx.team_roster(1))
    assert settled.fills
    for mp in (1, 4):
        rival = week_opponent(ctx, 1, mp)
        out = streaming_moves(ctx, 1, limit=30, mp=mp)
        assert out["win_prob"] == pytest.approx(MatchupModel(ctx, season_windows(ctx)).p_win(1, rival, mp), abs=1e-6)
        adds = {m["add"] for m in out["moves"]}
        assert bool(adds & set(settled.fills)) == (mp == 1)  # already counted later on, so he can't add anything


def test_the_pickup_is_a_typical_one_not_the_best_free_agent():
    ctx = context(make_snapshot())
    ranked = sorted((p.id for p in ctx.s.free_agents()), key=lambda p: -ctx.ros_value(p))
    assert pickup_pool(ctx)[0] == ranked[FA_SKIP]


def test_the_last_matchup_has_no_pickups_after_it():
    snap = make_snapshot()
    snap.current_matchup_period = max(snap.settings.matchup_periods)
    snap.current_period = snap.settings.matchup_periods[snap.current_matchup_period][0]
    ctx = context(snap)
    assert next_matchup_day(ctx) is None
    r = season_roster(ctx, 1, ctx.team_roster(1))
    assert not r.leaves and not r.joins


def test_a_team_over_its_limit_still_has_its_open_ir_slot():
    snap = make_snapshot()
    ctx = context(snap)
    full = season_roster(ctx, 1, ctx.team_roster(1))
    star = snap.players["1"].model_copy(update={"id": "new", "name": "New", "fantasy_team_id": 1})
    snap.players["new"] = star
    snap.team(1).roster.append(RosterEntry(player_id="new"))  # one too many
    more = context(snap)
    over = season_roster(more, 1, more.team_roster(1))
    assert len(full.spare) == len(over.spare) == 1
    # He takes the place of whoever goes for him, his double, so nothing else changes (more teammates, a hair less each).
    assert season_window(more, 1, over).mean == pytest.approx(season_window(ctx, 1, full).mean, rel=1e-3)


def test_a_player_cut_for_the_roster_limit_doesnt_come_back_next_week():
    snap = make_snapshot()
    star = snap.players["1"].model_copy(update={"id": "new", "name": "New", "fantasy_team_id": 1})
    snap.players["new"] = star
    snap.team(1).roster.append(RosterEntry(player_id="new"))  # one too many
    ctx = context(snap)
    roster = ctx.team_roster(1)
    r = season_roster(ctx, 1, roster)
    returns = ctx.returns(1, r.roster, r.leaves, r.joins)
    gone, = (p for p, (_, back) in returns.cuts.items() if back is None)
    assert len(returns.goes) > 1  # pickups join from the next matchup on, so there's a later stretch to come back in
    assert not any(ctx.stays(gone, returns).values())
    cut = season_roster(ctx, 1, [p for p in roster if p != gone])
    assert season_window(ctx, 1, r).mean == pytest.approx(season_window(ctx, 1, cut).mean)


def test_with_no_games_left_no_injury_costs_a_team_anything():
    snap = make_snapshot()
    snap.players["1"].injury_status = "OUT"
    ctx = context(snap)
    hurt = lambda ctx: {i["name"] for t in league_strength(ctx) for i in t.explanation["injuries"]}  # noqa: E731
    assert snap.players["1"].name in hurt(ctx)
    snap.current_period = max(d for days in snap.settings.matchup_periods.values() for d in days) + 1
    after = context(snap)
    assert not after.days and not hurt(after)
    assert not any("Injuries" in w["text"] for t in league_strength(after) for w in t.explanation["weaknesses"])


def test_a_category_courtside_cant_project_is_nobodys_strength():
    snap = make_snapshot()
    snap.settings.scoring = ScoringSettings(kind="categories", categories=["PTS", "REB", "FLAGRANTS"])
    for team in league_strength(context(snap)):
        assert [c["category"] for c in team.explanation["category_win_prob"]] == ["PTS", "REB"]
        assert "FLAGRANTS" not in team.explanation["summary"]


def test_a_game_under_way_stays_with_the_team_it_started_for():
    snap = make_snapshot()
    day = snap.current_period = next(d for d in range(2, 30) if len(snap.schedule.games[d]) >= 4)
    snap.fetched_at = datetime(2026, 11, 5, 1, tzinfo=timezone.utc)
    snap.schedule.team_tips = {day: {t: snap.fetched_at - timedelta(hours=1) for t in snap.schedule.games[day]}}
    ctx = context(snap)
    own, theirs = ([p for p in ctx.team_roster(t) if ctx.started(p)] for t in (1, 2))
    tonight = ctx.project_window(ctx.team_roster(1), [day], team_id=1)
    gone = max(own, key=lambda p: tonight.points.get(p, 0.0))
    moved = [p for p in ctx.team_roster(1) if p != gone] + [theirs[0]]
    after = ctx.project_window(moved, [day, day + 1, day + 2], team_id=1)
    assert ctx.project_window(moved, [day], team_id=1).points == pytest.approx(tonight.points)  # nothing moves tonight
    assert after.starts.get(theirs[0], 0) > 0  # the new player starts from tomorrow
    assert after.starts[gone] == pytest.approx(tonight.starts[gone])  # and the one who left plays no more after it


def _tonight(hours: dict[str, float]) -> tuple[AnalysisContext, int]:
    """A league on a night of games: each NBA team's tipped off ``hours`` ago (still to come, if negative; an hour ago
    if it isn't named)."""
    snap = make_snapshot()
    day = snap.current_period = next(d for d in range(2, 30) if len(snap.schedule.games[d]) >= 4)
    snap.fetched_at = datetime(2026, 11, 5, 1, tzinfo=timezone.utc)
    snap.schedule.team_tips = {day: {t: snap.fetched_at - timedelta(hours=hours.get(t, 1)) for t in snap.schedule.games[day]}}
    for entry, slot in zip(snap.team(1).roster, ["G", "F", "C", "UT", "UT", "BE", "BE", "BE"]):
        entry.slot = slot
    return context(snap), day


def test_a_pickup_for_somebody_playing_tonight_starts_tomorrow():
    # ESPN locks a player when his game starts, so nobody can have his spot until the next day.
    ctx, day = _tonight({})
    ctx, day = _tonight({t: -2 for t in ctx.s.schedule.games[day][::2]})  # half of tonight's games haven't started
    roster = ctx.team_roster(1)
    playing, idle = (next(p for p in roster if ctx.started(p) == s) for s in (True, False))
    free = next(p.id for p in ctx.s.free_agents() if ctx.first_day(p.id) == day and ctx.p_play(p.id).get(day))  # on later tonight
    swap = _swap(ctx, roster, free, playing)
    assert set(swap.roster) == {*roster, free} and swap.leaves == {playing: day + 1} and swap.joins == {free: day + 1}
    assert season_window(ctx, 1, swap, [day]).points == pytest.approx(ctx.project_window(roster, [day], team_id=1).points)
    assert season_window(ctx, 1, swap, [day + 1, day + 2]).games.get(free, 0) > 0
    assert _swap(ctx, roster, free, idle) == SeasonRoster([p for p in roster if p != idle] + [free])  # he can go tonight

    on = [t for t in ctx.s.schedule.games[day] if ctx.today_state(t) == "live"]
    for i, p in enumerate(roster):
        ctx.s.players[p].pro_team = on[i % len(on)]  # the whole team is playing now
    ctx.s.team(1).roster[4].slot = "BE"  # and there's a starting slot left for tonight's late games
    ctx = context(ctx.s)
    out = streaming_moves(ctx, 1, limit=30)
    tomorrow_on = [d for d in ctx.matchup_days(ctx.s.current_matchup_period) if d > day]
    assert out["moves"] and all(ctx.started(m["drop"]) for m in out["moves"])
    assert all(m["games_this_week"] == pytest.approx(ctx.expected_games(m["add"], tomorrow_on)) for m in out["moves"])
    assert out["plan"] is None or out["plan"]["steps"][0]["period"] > day


def test_a_pickup_waits_for_the_player_who_has_to_go_to_ir_for_him():
    # He's out, but his team is playing, so ESPN has him locked on the bench until tomorrow like everyone else in that game.
    ctx, day = _tonight({t: -2 for t in make_snapshot().schedule.games[2]})
    snap = ctx.s
    now_on, hurt = snap.schedule.games[day][0], snap.team(1).roster[6].player_id
    snap.schedule.team_tips[day][now_on] = snap.fetched_at - timedelta(hours=0.5)
    snap.players[hurt].pro_team, snap.players[hurt].injury_status = now_on, "OUT"
    snap.players[hurt].expected_return = snap.schedule.period_dates[day] + timedelta(days=20)
    ctx = context(snap)
    roster, week = ctx.team_roster(1), ctx.matchup_days(1)
    assert _room(ctx, 1, roster) == (True, hurt) and ctx.started(hurt)
    base = ctx.project_window(roster, week, team_id=1)
    tonight = [p.id for p in snap.free_agents() if ctx.first_day(p.id) == day and ctx.p_play(p.id).get(day)]
    out = streaming_moves(ctx, 1, limit=30)
    moves = {m["add"]: m for m in [*add_drop_moves(ctx, 1, ctx.project_window(roster, team_id=1), limit=30), *out["moves"]]}
    assert set(tonight) & set(moves)
    for fa, m in moves.items():
        from_tomorrow = ctx.project_window(roster + [fa], week, team_id=1, joins={fa: day + 1})
        assert m["to_ir"] == hurt and m["delta_this_week"] == pytest.approx(from_tomorrow.mean - base.mean)
    assert out["plan"] is None or out["plan"]["steps"][0]["period"] > day


def _late_game(days_left: int) -> tuple[LeagueSnapshot, int, list[str]]:
    """The night's early games are over, with all of team 1 in them but its last player, who's off. The free agents play late.
    The matchup ends ``days_left`` days after tonight. Its last four players are ones the season can do without."""
    ctx, day = _tonight({})
    snap = ctx.s
    late, done = snap.schedule.games[day][0], snap.schedule.games[day][1]
    snap.schedule.team_tips[day] |= {late: snap.fetched_at + timedelta(hours=2), done: snap.fetched_at - timedelta(hours=4)}
    snap.settings.matchup_periods[1] = list(range(1, day + days_left + 1))
    roster = [e.player_id for e in snap.team(1).roster]
    idle = next(t for t in sorted({p.pro_team for p in snap.players.values()}) if t not in snap.schedule.games[day])
    for pid in roster:
        snap.players[pid].pro_team = done
    snap.players[roster[7]].pro_team = idle
    for free in snap.free_agents():
        free.pro_team, free.eligible_slots, free.positions = late, [], ["PG", "SF", "C"]
    snap.team(1).roster[4].slot = "BE"  # there's a starting slot open for the late game
    for d in range(day + 1, day + days_left + 1):
        snap.schedule.games[d] = ["NEXT"]
    return snap, day, roster


def _spare_parts(snap, roster: list[str]) -> AnalysisContext:
    ctx = context(snap)
    for pid in roster[4:]:
        ctx.value_pg[pid] = 0.1
    ctx._ros_value.clear()
    assert [ctx.started(p) for p in roster[4:]] == [True, True, True, False]
    return ctx


def test_a_late_pickup_goes_in_for_somebody_who_isnt_playing_yet():
    # The last night of a matchup: three players with nothing left this week are locked, and only a fourth can go.
    snap, day, roster = _late_game(0)
    out = streaming_moves(_spare_parts(snap, roster), 1)
    assert out["moves"] and {m["drop"] for m in out["moves"]} == {roster[7]} and out["moves"][0]["delta_this_week"] > 1


def test_a_streaming_plan_starts_tonight_if_somebody_can_still_go():
    # One free agent plays tonight and another tomorrow. In a locked player's spot there's only time for tomorrow's.
    snap, day, roster = _late_game(1)
    tonight, tomorrow, *rest = [p.id for p in snap.free_agents()]
    snap.players[tomorrow].pro_team = "NEXT"
    for pid in rest:
        snap.players[pid].pro_team = "OFF"  # nothing this week, but worth a spot after it
    for d in range(day + 2, max(snap.schedule.games) + 1):
        snap.schedule.games[d].append("OFF")
    steps = streaming_moves(_spare_parts(snap, roster), 1)["plan"]["steps"]
    assert [(s["period"], s["add"], s["drop"]) for s in steps] == [(day, tonight, roster[7]), (day + 1, tomorrow, tonight)]


def test_a_move_that_adds_nothing_isnt_shown(monkeypatch):
    # With every game of the matchup over nobody can help. The same points added up in another order can still differ in the
    # last digits, which used to pass for a gain.
    snap, day, roster = _late_game(0)
    snap.schedule.team_tips[day] = {t: snap.fetched_at - timedelta(hours=4) for t in snap.schedule.games[day]}
    snap.matchups = [m for m in snap.matchups if m.matchup_period != 1]
    ctx, plain = context(snap), AnalysisContext.project_window

    def rounded_badly(self, players, *args, **kwargs):
        w = plain(self, players, *args, **kwargs)
        w.mean += 1e-13 * len(set(players) - set(roster))
        return w

    monkeypatch.setattr(AnalysisContext, "project_window", rounded_badly)
    out = streaming_moves(ctx, 1)
    assert not out["moves"] and out["plan"] is None


@pytest.mark.parametrize("categories", [False, True])
def test_a_team_over_its_limit_still_gets_tonights_games_from_everyone_in_them(categories):
    ctx, day = _tonight({})
    snap = ctx.s
    if categories:
        snap.settings.scoring = ScoringSettings(kind="categories", categories=NINE_CAT)
    # One player too many: the worst in the league, who's in tonight's lineup and playing now.
    worst = min((p.id for p in snap.free_agents()), key=ctx.ros_value)
    snap.players[worst].pro_team, snap.players[worst].fantasy_team_id = snap.schedule.games[day][0], 1
    snap.team(1).roster[4].slot = "BE"
    snap.team(1).roster.append(RosterEntry(player_id=worst, slot="UT"))
    snap.settings.matchup_periods[1] = [d for d in snap.settings.matchup_periods[1] if d <= day]  # the matchup ends tonight
    ctx = context(snap)
    own = ctx.team_roster(1)
    assert ctx.returns(1, own).cuts == {worst: (day, None)}
    q, level, _ = ctx.under_way(1)[worst]
    left = q * ctx.today_left(worst)  # the part of a game he still has to play
    assert left > 0.3
    assert ctx.project_window(own, [day], team_id=1).starts[worst] == pytest.approx(left)

    plan = lineup_plan(ctx, 1, n_days=2)
    row = next(x for x in plan[0]["starters"] if x["player_id"] == worst)
    assert row["projected"] == pytest.approx(ctx.proj[worst].fp_pg * q * level)
    assert worst not in {x["player_id"] for k in ("starters", "bench", "no_game", "out", "played") for x in plan[1][k]}

    team = MatchupSimulator(ctx, seed=3).simulate(1, 2, 1, n=6000)["teams"][0]
    assert next(x["games"] for x in team["players"] if x["player_id"] == worst) == pytest.approx(left, rel=0.05)


def test_a_team_with_no_bench_has_no_cover_even_while_its_star_is_playing():
    snap = make_snapshot(roster=5)
    snap.settings.roster_slots = {"G": 1, "F": 1, "C": 1, "UT": 2}
    ctx = context(snap)
    star = max(ctx.team_roster(1), key=ctx.ros_value)
    snap.current_period = day = next(d for d in range(2, 30) if snap.players[star].pro_team in snap.schedule.games[d])
    snap.fetched_at = datetime(2026, 11, 5, 1, tzinfo=timezone.utc)
    snap.schedule.team_tips = {day: {t: snap.fetched_at - timedelta(hours=1) for t in snap.schedule.games[day]}}
    ctx = context(snap)
    assert star in ctx.under_way(1)
    depth = next(t for t in league_strength(ctx) if t.team_id == 1).explanation["depth"]
    assert depth["cover_player"] == snap.players[star].name and depth["cover"] == pytest.approx(0, abs=1e-9)


# -- the same numbers everywhere ----------------------------------------------------------------------

@pytest.mark.parametrize("categories", [False, True])
def test_a_trade_starts_from_the_odds_rankings_show(categories):
    snap = make_snapshot()
    if categories:
        snap.settings.scoring = ScoringSettings(kind="categories", categories=NINE_CAT)
    ctx = context(snap)
    odds = {t.team_id: (t.playoff_odds, t.title_odds) for t in league_strength(ctx)}
    a, b = ctx.team_roster(1), ctx.team_roster(2)
    for side in TradeEvaluator(ctx).evaluate(1, 2, [a[0]], [b[0]])["sides"]:
        assert (side["before_playoff_odds"], side["before_title_odds"]) == odds[side["team_id"]]


@pytest.mark.parametrize("categories", [False, True])
def test_the_simulator_agrees_with_the_matchup_list_for_a_later_week(categories):
    snap = make_snapshot()
    if categories:
        snap.settings.scoring = ScoringSettings(kind="categories", categories=NINE_CAT)
    ctx = context(snap)
    quick = MatchupModel(ctx, season_windows(ctx))
    for mp in (1, 4):
        r = MatchupSimulator(ctx, seed=1).simulate(1, 2, mp, n=6000)
        assert r["teams"][0]["win_prob"] + r["tie_prob"] / 2 == pytest.approx(quick.p_win(1, 2, mp), abs=0.05)
        if categories:
            won = [r["categories"]["a_cats_mean"], r["categories"]["b_cats_mean"]]
            assert list(quick.categories_won(1, 2, mp)) == pytest.approx(won, abs=0.15)


@pytest.mark.parametrize("categories", [False, True])
def test_the_weeks_list_has_what_the_league_is_won_in(categories):
    from app.routers.matchups import matchups
    from app.services.analysis import LeagueAnalysis

    snap = make_snapshot()
    if categories:
        snap.settings.scoring = ScoringSettings(kind="categories", categories=NINE_CAT)
    rows = matchups(LeagueAnalysis("league", 1, snap), None)["matchups"]
    assert rows
    for m in rows:
        if categories:
            assert 7 < m["home_cats"] + m["away_cats"] < 9  # the rest are level
            assert (m["home_cats"] > m["away_cats"]) == (m["home_win_prob"] > 0.5)
        else:
            assert m["home_cats"] is None and m["away_cats"] is None


@pytest.mark.parametrize("categories", [False, True])
def test_a_trades_win_chance_is_the_matchup_models_own(categories):
    """Late weeks swing more (LATE_WEEK_CV): the yardstick for a trade has to know that as the matchup page does."""
    snap = make_snapshot()
    if categories:
        snap.settings.scoring = ScoringSettings(kind="categories", categories=NINE_CAT)
    snap.current_matchup_period = max(snap.settings.matchup_periods) - 1
    snap.current_period = snap.settings.matchup_periods[snap.current_matchup_period][0]
    ctx = context(snap)
    windows = season_windows(ctx)
    mm, mps = MatchupModel(ctx, windows), ctx.remaining_mps()
    assert len(mps) == 2 and ctx.late_week_cv(mps[-1]) > 0
    want = sum(mm.p_win(1, o, mp) for o in windows if o != 1 for mp in mps) / (len(windows) - 1) / len(mps)
    assert AllPlay(ctx, windows).win_chance(1, windows[1]) == pytest.approx(want, abs=1e-9)


def test_odds_add_up_to_the_places_there_are():
    ctx = context(make_snapshot())
    sim = simulate_season(ctx, MatchupModel(ctx, season_windows(ctx)))
    assert sum(r["title_odds"] for r in sim.values()) == pytest.approx(1.0)
    assert sum(r["playoff_odds"] for r in sim.values()) == pytest.approx(ctx.s.settings.playoff_teams)


# -- teammates who are out ----------------------------------------------------------------------------

def _team_of_three():
    """Three players alone on a pro team: a point guard who sits, another point guard and a center, equals."""
    snap = make_snapshot()
    ids = list(snap.players)[:3]
    for pid in snap.players:
        snap.players[pid].pro_team = "BBB" if pid not in ids else "AAA"
    for pid, pos in zip(ids, (["PG"], ["PG"], ["C"])):
        snap.players[pid].positions = pos
    ctx = context(snap)
    for pid in ids:
        ctx.proj[pid].fp_pg, ctx.proj[pid].mpg = 30.0, 28.0
    return ctx, ids


def test_an_absence_helps_the_players_at_his_position_most():
    ctx, (star, guard, center) = _team_of_three()
    ctx.proj[star].games_out = 4
    day = min(ctx.team_days["AAA"])
    assert ctx.teammates(guard)[day] > ctx.teammates(center)[day] + 0.05 > 1.05


def test_overlap_is_by_distance_on_the_floor():
    def overlap(a, b):
        return float(C._overlap(C._spot(a), C._spot(b)))

    assert overlap(["PG"], ["PG"]) == 1.0
    assert overlap(["PG"], ["SG"]) == 0.5
    assert overlap(["PG"], ["C"]) == 0.0
    assert overlap([], ["C"]) == 0.0  # no position known: only the team-wide part applies


def test_the_next_week_counts_his_teammates_injuries():
    """What the player pages call the next 7 days: up while a teammate is out, with the season projection unmoved."""
    from app.services.analysis import LeagueAnalysis
    from app.services.present import player_rows

    def rows(status):
        snap = make_snapshot(injured={"1": status})
        snap.players["1"].expected_return = snap.schedule.period_dates[15]
        mates = [p for p in snap.players if p != "1" and snap.players[p].pro_team == snap.players["1"].pro_team]
        return {r["id"]: r for r in player_rows(LeagueAnalysis("league", 1, snap), mates)}

    healthy, without = rows("ACTIVE"), rows("OUT")
    lift = {p: without[p]["week_fp_pg"] / healthy[p]["week_fp_pg"] for p in healthy}
    assert min(lift.values()) > 1.0 and max(lift.values()) > 1.02
    assert all(without[p]["fp_pg"] == healthy[p]["fp_pg"] for p in healthy)


# -- add/drop and streaming ---------------------------------------------------------------------------

def test_an_open_spot_takes_a_pickup_without_a_drop():
    snap = make_snapshot()
    snap.team(1).roster.pop()
    ctx = context(snap)
    moves = add_drop_moves(ctx, 1, ctx.project_window(ctx.team_roster(1), team_id=1))
    assert moves and all(m["drop"] is None and m["drop_name"] is None and m["to_ir"] is None for m in moves)


def test_a_player_who_can_go_on_ir_makes_the_room():
    snap = make_snapshot(injured={"1": "OUT"})
    snap.players["1"].expected_return = snap.schedule.period_dates[30]
    ctx = context(snap)
    moves = add_drop_moves(ctx, 1, ctx.project_window(ctx.team_roster(1), team_id=1))
    assert moves and moves[0]["drop"] is None and moves[0]["to_ir"] == "1"


def test_streaming_stops_when_the_adds_are_used_up():
    snap = make_snapshot()
    snap.settings.acquisition_limit_per_matchup = 3
    snap.team(1).adds_used = 3
    out = streaming_moves(context(snap), 1)
    assert out["adds_left"] == 0 and not out["moves"] and out["plan"] is None


def test_a_streaming_plan_keeps_to_the_adds_left_and_never_takes_a_player_back():
    snap = make_snapshot()
    snap.settings.acquisition_limit_per_matchup = 7
    snap.team(1).adds_used = 4
    snap.team(1).roster.pop()
    ctx = context(snap)
    out = streaming_moves(ctx, 1)
    assert out["adds_left"] == 3
    if out["plan"]:
        steps = out["plan"]["steps"]
        assert 1 <= len(steps) <= 3 and len({s["add"] for s in steps}) == len(steps)
        assert [s["period"] for s in steps] == sorted(s["period"] for s in steps)
        assert [s["drop"] for s in steps[1:]] == [s["add"] for s in steps[:-1]]  # each one drops the last
        assert out["plan"]["win_prob_gain"] > max(m["win_prob_gain"] for m in out["moves"])


def test_a_streaming_plan_stops_at_the_adds_left_and_at_those_worth_making(monkeypatch):
    snap = make_snapshot()
    snap.team(1).roster.pop()
    ctx = context(snap)
    roster, days, free = ctx.team_roster(1), ctx.matchup_days(1), [p.id for p in snap.free_agents()]

    def adds(left: int) -> int:
        plan = I._stream_plan(ctx, 1, roster, None, free, days, left)
        return len(plan["steps"]) if plan else 0

    assert [adds(1), adds(2)] == [1, 2] and adds(7) > 2
    monkeypatch.setattr(I, "MIN_ADD_GAIN", 50.0)  # as if an add had to bring fifty games of a typical pickup
    assert adds(7) == 0


def test_the_free_agents_tried_are_those_with_the_most_left_this_week(monkeypatch):
    snap = make_snapshot()
    ctx = context(snap)
    games = {p.id: ctx.expected_games(p.id, ctx.matchup_days(1)) for p in snap.free_agents()}
    many, few = max(games, key=games.get), min(games, key=games.get)
    for pid, minutes in ((many, 34), (few, 35)):
        snap.players[pid].history = [make_line(season, 75, minutes, 1.6) for season in (2024, 2025, 2026)]
    ctx = context(snap)
    assert ctx.value_pg[few] > ctx.value_pg[many]
    monkeypatch.setattr(I, "STREAMERS", 1)
    assert [m["add"] for m in streaming_moves(ctx, 1, plan=False)["moves"]] == [many]


def test_a_lineup_day_offers_the_player_who_would_really_take_the_slot():
    ctx = context(make_snapshot())
    names = {ctx.proj[p].name for p in ctx.team_roster(1)}
    for day in lineup_plan(ctx, 1):
        starting = {s["name"] for s in day["starters"]}
        for s in day["starters"]:
            assert s["alternative"] is None or s["alternative"] in names - starting
        assert "played" in day


# -- ESPN's settings ----------------------------------------------------------------------------------

def _settings(scoring_type: str, stats: list[int], **extra):
    items = [{"statId": s, "points": 1.0} for s in stats]
    return parse_settings({"settings": {"scoringSettings": {"scoringType": scoring_type, "scoringItems": items}, **extra}}, 2027)


def test_a_total_points_league_is_scored_in_points():
    s = _settings("TOTAL_SEASON_POINTS", [0, 6])
    assert s.scoring.kind == "points" and s.scoring.points == {"PTS": 1.0, "REB": 1.0}
    assert "total points" in s.unsupported[0]


def test_a_roto_league_says_its_standings_arent_modelled():
    s = _settings("ROTO", [0, 6, 3])
    assert s.scoring.kind == "categories" and "Rotisserie" in s.unsupported[0]


def test_a_plain_league_has_nothing_left_out():
    assert _settings("H2H_POINTS", [0, 6, 3]).unsupported == []


def test_a_scored_stat_courtside_doesnt_know_is_reported():
    assert "doesn't recognize" in _settings("H2H_POINTS", [0, 9999]).unsupported[0]


def test_each_category_and_most_categories_leagues_differ():
    assert _settings("H2H_CATEGORY", [0, 6]).scoring.each_category
    assert not _settings("H2H_MOST_CATEGORIES", [0, 6]).scoring.each_category


def test_the_seeding_rule_and_adds_used_come_from_espn():
    assert _settings("H2H_POINTS", [0], scheduleSettings={"playoffSeedingRule": "TOTAL_POINTS_SCORED"}
                     ).playoff_seeding_tiebreaker == "TOTAL_POINTS_SCORED"
    data = {"status": {"currentMatchupPeriod": 5}, "teams": [
        {"id": 1, "transactionCounter": {"matchupAcquisitionTotals": {"4": 7, "5": 2}}},
        {"id": 2, "transactionCounter": {"matchupAcquisitionTotals": {"4": 7}}}, {"id": 3}]}
    assert [t.adds_used for t in parse_teams(data)] == [2, 0, None]


def test_a_demo_leagues_free_agents_can_be_picked_up_today(monkeypatch):
    """ESPN marks everyone as on waivers outside a league, which kept every pickup in a demo or imported league
    from playing for days and left its streaming list empty."""
    from fbb.connectors import demo

    ms = lambda day: int((datetime(2026, 10, 20, 23, tzinfo=timezone.utc) + timedelta(days=day)).timestamp() * 1000)  # noqa: E731
    raw = {
        "pool": [{"id": i, "status": "WAIVERS", "waiverProcessDate": ms(5), "player": {
            "id": i, "fullName": f"P {i}", "proTeamId": 1 + i % 30, "eligibleSlots": [0, 5, 11], "defaultPositionId": 1,
            "ownership": {"averageDraftPosition": float(i)}}} for i in range(1, 80)],
        "schedule": {"settings": {"proTeams": [
            {"id": t, "proGamesByScoringPeriod": {str(d): [{"date": ms(d - 1)}] for d in range(1, 170, 2)}} for t in range(1, 31)]}},
        "meta": {"currentScoringPeriod": {"id": 1}}, "injuries.json": {}, "news.json": {},
    }
    monkeypatch.setattr(demo, "_cached", lambda name, ttl, fetch: raw[name.split("_")[0]])
    snap = demo.DemoConnector(season=2027, team_count=4).fetch_snapshot()
    assert snap.free_agents() and not any(p.on_waivers or p.waiver_clears for p in snap.players.values())


def test_trades_close_at_the_deadline():
    snap = make_snapshot()
    ctx = context(snap)
    assert not trades_closed(ctx)  # no deadline
    snap.fetched_at = datetime(2027, 2, 1, tzinfo=timezone.utc)
    snap.settings.trade_deadline = snap.fetched_at + timedelta(days=1)
    assert not trades_closed(ctx)
    snap.settings.trade_deadline = snap.fetched_at - timedelta(days=1)
    assert trades_closed(ctx)


# -- NBA.com ------------------------------------------------------------------------------------------

def test_nba_com_is_left_alone_for_a_while_after_it_doesnt_answer(monkeypatch):
    calls = []

    class Down:
        def __init__(self, **_):
            calls.append(1)

        def dashboards(self, *_):
            raise ConnectorError("no answer")

        def close(self):
            pass

    monkeypatch.setattr("fbb.connectors.nba_stats.NbaStatsClient", Down)
    monkeypatch.setattr(X, "_nba_down", {})
    for _ in range(3):
        with pytest.raises(ConnectorError):
            X.refresh_live(2027, cloud=False)
    assert len(calls) == 1
    X._nba_down[2027] -= X.NBA_RETRY
    with pytest.raises(ConnectorError):
        X.refresh_live(2027, cloud=False)
    assert len(calls) == 2
