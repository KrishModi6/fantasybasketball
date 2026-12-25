"""Injuries: who is out, for how long, and what that does to a week, a lineup and a trade."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from factories import make_snapshot
from fbb.connectors.espn import attach_injuries
from fbb.context import AnalysisContext
from fbb.improve import add_drop_moves, diagnose, lineup_plan, streaming_moves
from fbb.matchup_sim import MatchupSimulator
from fbb.models import GameLog, PlayerOverride, RosterEntry, ScoringSettings
from fbb.projections import BACK_LEVEL, ProjectionEngine, games_from_injury_note, return_chances, season_availability
from fbb.rosters import next_matchup_day, pickup_pool, season_roster, season_windows
from fbb.strength import MatchupModel, team_windows
from fbb.trades import TradeEvaluator
from fbb.valuation import healthy_free_agents, player_values, replacement_ros

NINE_CAT = ["FG%", "FT%", "3PM", "REB", "AST", "STL", "BLK", "TO", "PTS"]


def out(snap, pid: str = "1", status: str = "OUT", games: int = 0, note: str | None = None) -> list[int]:
    """Lists a player as out, with a return date after his team's next ``games`` games (none for 0). Those games' and
    the later ones' days."""
    p = snap.players[pid]
    days = [d for d, teams in sorted(snap.schedule.games.items()) if p.pro_team in teams and d >= snap.current_period]
    p.injury_status, p.injury_note = status, note
    p.expected_return = snap.schedule.period_dates[days[games - 1] + 1] if games else None
    return days


def context(snap) -> AnalysisContext:
    return AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())


# -- how players come back ----------------------------------------------------------------------------

@pytest.mark.parametrize("status", sorted(BACK_LEVEL))
@pytest.mark.parametrize("missed", [0, 1, 2, 5, 40])
@pytest.mark.parametrize("sure", [0, 1, 6])
def test_a_return_gets_likelier_game_by_game_and_never_beats_its_date(status, missed, sure):
    back = return_chances(status, 40, missed, sure)
    assert len(back) == 40 and back[:sure] == [0.0] * sure
    assert all(0 < x < 1 for x in back[sure:]) and back == sorted(back)


def test_long_absences_and_dates_still_ahead_mean_slower_returns():
    first = lambda *a: return_chances("OUT", 30, *a)[a[1] if len(a) > 1 else 0]  # noqa: E731
    assert first(1) > first(3) > first(10) > first(30)
    assert first(3) > first(3, 4)  # his first game after a date is no sure thing
    assert return_chances("DAY_TO_DAY", 30, 2)[0] > first(2)


def test_a_season_with_fewer_games_than_the_absence_is_over():
    assert return_chances("OUT", 3, 2, 8) == [0.0] * 3
    assert return_chances("OUT", 0, 2) == []


def test_espns_return_date_is_the_first_day_he_might_play():
    snap = make_snapshot()
    days = out(snap, games=3)
    ctx = context(snap)
    pr, plays = ctx.proj["1"], ctx.p_play("1")
    assert [plays[d] for d in days[:3]] == [0.0] * 3
    assert 0.1 < plays[days[3]] / pr.availability < 0.5  # it used to be 1: back for sure, the day ESPN says
    assert plays[days[3]] < plays[days[6]] < plays[days[40]] < pr.availability
    assert 3 < pr.games_out < pr.games_lost < 20
    assert ctx.expected_games("1") == pytest.approx(
        pr.availability * (sum(d in ctx.days for d in days) - pr.games_lost), rel=1e-6)


@pytest.mark.parametrize("how", ["date", "note"])
def test_a_season_ending_injury_leaves_nothing(how):
    snap = make_snapshot()
    out(snap, note="Player 1 underwent season-ending surgery." if how == "note" else None)
    if how == "date":
        snap.players["1"].expected_return = date(2027, 10, 1)
    ctx = context(snap)
    pr = ctx.proj["1"]
    assert set(pr.chance_back) == {0.0} and ctx.expected_games("1") == 0 and ctx.ros_value("1") == 0
    assert pr.absence() == "is out for the rest of the season"


def test_the_longer_of_the_date_and_the_note_counts():
    snap = make_snapshot()
    out(snap, games=2, note="Player 1 will miss 4 weeks, the team announced.")
    assert context(snap).proj["1"].chance_back.count(0.0) == int(28 * 82 / 174)
    out(snap, games=20, note="Player 1 will miss 4 weeks, the team announced.")
    assert context(snap).proj["1"].chance_back.count(0.0) == 20


@pytest.mark.parametrize("games", [0, 2])
def test_a_members_word_beats_the_injury_report(games):
    snap = make_snapshot()
    days = out(snap, games=9)
    snap.overrides = [PlayerOverride(player_id="1", out_games=games)]
    ctx = context(snap)
    plays, usual = ctx.p_play("1"), ctx.proj["1"].availability
    assert [plays[d] for d in days[: games + 3]] == [0.0] * games + [pytest.approx(usual)] * 3


def _tonight_and_tomorrow(how: str) -> list[AnalysisContext]:
    """Player 1 is hurt in tonight's game: the league as it is late tonight, and the next morning with the same news."""
    out_contexts = []
    for wait in (0, 1):
        snap = make_snapshot()
        p = snap.players["1"]
        day = next(d for d, teams in sorted(snap.schedule.games.items()) if p.pro_team in teams and d > 20)
        snap.current_period, snap.current_matchup_period = day + wait, next(
            mp for mp, ds in snap.settings.matchup_periods.items() if day + wait in ds)
        p.recent_games = [GameLog(season=2027, period=d, team=p.pro_team, minutes=30, stats={"PTS": 20, "REB": 5})
                          for d, teams in sorted(snap.schedule.games.items()) if p.pro_team in teams and d <= day]
        if how == "override":
            snap.overrides = [PlayerOverride(player_id="1", out_games=20, set_period=day + 1)]
        else:
            p.injury_status = "DAY_TO_DAY" if how == "day to day" else "OUT"
            p.injury_note = {"season": "Player 1 underwent season-ending surgery.", "weeks": "Player 1 will miss six weeks."}.get(how)
        out_contexts.append(context(snap))
    return out_contexts


@pytest.mark.parametrize("how", ["day to day", "out", "weeks", "season", "override"])
def test_news_from_tonights_game_counts_tonight(how):
    """He has minutes in today's game, so he played it, and everything after it is as the next morning will have it."""
    tonight, tomorrow = _tonight_and_tomorrow(how)
    day = tonight.s.current_period
    later = [d for d in tomorrow.days if d in tonight.team_days[tonight.s.players["1"].pro_team]]
    assert tonight.p_play("1")[day] == 1.0 and day not in tonight.back_by("1")
    assert [tonight.p_play("1")[d] for d in later] == pytest.approx([tomorrow.p_play("1")[d] for d in later], abs=0.03)
    assert tonight.back_on("1") == tomorrow.back_on("1") > day
    assert tonight.proj["1"].games_lost == pytest.approx(tomorrow.proj["1"].games_lost)
    if how == "override":
        assert sum(tonight.p_play("1")[d] == 0 for d in later) == 20


def test_a_questionable_player_who_plays_tonight_isnt_out():
    """The tag was about tonight's game."""
    snap = make_snapshot()
    p = snap.players["1"]
    snap.current_period = day = next(d for d, teams in sorted(snap.schedule.games.items()) if p.pro_team in teams)
    p.injury_status = "QUESTIONABLE"
    assert context(snap).back_by("1")
    p.recent_games = [GameLog(season=2027, period=day, team=p.pro_team, minutes=12, stats={"PTS": 9})]
    ctx = context(snap)
    assert ctx.back_by("1") == {} and ctx.proj["1"].games_lost == 0


def test_games_out_set_by_a_member_end_once_he_plays_again():
    snap = make_snapshot()
    p = snap.players["1"]
    days = [d for d, teams in sorted(snap.schedule.games.items()) if p.pro_team in teams]
    snap.overrides = [PlayerOverride(player_id="1", out_games=6, set_period=days[0])]
    snap.current_period = days[3]
    assert context(snap).proj["1"].games_out == 3
    p.recent_games = [GameLog(season=2027, period=days[2], team=p.pro_team, minutes=30, stats={"PTS": 20})]
    assert context(snap).proj["1"].games_out == 0


def test_a_player_done_for_the_season_never_comes_back_in_it():
    """The NBA plays on after the last matchup, and a return then costs nobody his spot."""
    snap = make_snapshot()
    out(snap, note="Player 1 underwent season-ending surgery.")
    snap.team(1).roster[0].slot = "IR"
    _good_free_agents(snap)
    snap.team(1).roster.append(RosterEntry(player_id="40"))
    snap.players["40"].fantasy_team_id = 1
    ctx = context(snap)
    assert max(ctx.p_play("1")) > max(ctx.days)  # his team has games after the fantasy season
    assert ctx.back_on("1") == float("inf") and ctx.roster_cuts(1, ctx.team_roster(1)) == {}
    assert not any(m["also"] for m in add_drop_moves(ctx, 1, team_windows(ctx)[1]))


def test_an_absence_lowers_the_bar_only_for_the_games_it_costs():
    """In an IR slot he costs his team a pickup's games only once he's back, so his value over replacement is what he
    does himself less those."""
    snap = make_snapshot()
    out(snap, games=10)
    ctx = context(snap)
    row, left = player_values(ctx)["1"], sum(d in ctx.team_days[snap.players["1"].pro_team] for d in ctx.days)
    lost = ctx.proj["1"].games_lost
    assert ctx.proj["1"].games_out < lost
    assert row["vorp"] == pytest.approx(row["ros_value"] - replacement_ros(ctx) * (1 - lost / left))


def test_the_app_says_why_he_isnt_counted_on_yet():
    snap = make_snapshot()
    out(snap, games=1)
    detail = context(snap).proj["1"].adjustments[-1].detail
    assert detail.startswith("ESPN's return date is ") and "1 game from now" in detail and "come back gradually" in detail
    out(snap)
    assert context(snap).proj["1"].adjustments[-1].detail.startswith("Listed out, with no return date ahead.")


def test_absences_read_right_in_a_sentence():
    snap = make_snapshot()
    pr = context(snap).proj["1"]
    pr.games_out = 1.0
    assert pr.absence() == "is expected to miss about 1 more game"
    pr.chance_back = return_chances("OUT", 40, 4, 3)
    pr.games_out = 5.0
    assert pr.absence() == f"is likely out for about 5 more games (absences like his average {round(pr.games_lost)})"
    pr.chance_back, pr.games_out = return_chances("OUT", 40, 0), 0.0
    assert pr.absence().startswith("may miss more time (absences like his average ")


@pytest.mark.parametrize("feed,report,status", [
    ("DAY_TO_DAY", "OUT", "OUT"),  # ruled out on game day, before the fantasy feed says so
    ("ACTIVE", "DAY_TO_DAY", "DAY_TO_DAY"),
    ("INJURY_RESERVE", "OUT", "INJURY_RESERVE"),  # only the feed knows this one
    ("OUT", "DAY_TO_DAY", "OUT"),
    ("OUT", None, "OUT"),
])
def test_the_more_serious_of_espns_two_statuses_counts(feed, report, status):
    snap = make_snapshot(injured={"1": feed})
    attach_injuries(snap.players, {"1": {"status": report, "note": "A note.", "return_date": date(2026, 11, 2)}})
    p = snap.players["1"]
    assert (p.injury_status, p.injury_note, p.expected_return) == (status, "A note.", date(2026, 11, 2))


# -- what it does to a week ---------------------------------------------------------------------------

def test_an_injured_player_comes_back_once_and_stays_back():
    """The simulator draws his return once a week, and the quick odds hold the same spread: his games come together."""
    snap = make_snapshot()
    out(snap, games=1)
    ctx = context(snap)
    days = ctx.matchup_days(1)
    sim = MatchupSimulator(ctx, seed=6)
    totals = sim._simulate_team(*sim._plan(["1"], days, set()), 60_000)[0] @ ctx.w_fp
    quick = ctx.project_window(["1"], days)
    assert totals.mean() == pytest.approx(quick.mean, rel=0.03)
    assert totals.std() == pytest.approx(quick.var ** 0.5, rel=0.03)
    alone = sum(ctx.project_window(["1"], [d]).var for d in days)  # as if every game were a fresh draw
    assert quick.var > 1.1 * alone


@pytest.mark.parametrize("categories", [False, True])
@pytest.mark.parametrize("mp", [1, 2])
def test_the_simulator_agrees_with_the_quick_odds_on_a_hurt_roster(categories, mp):
    snap = make_snapshot()
    if categories:
        snap.settings.scoring = ScoringSettings(kind="categories", categories=NINE_CAT)
    for i, pid in enumerate(("1", "3", "4", "10", "13", "15")):
        out(snap, pid, status=("OUT", "DAY_TO_DAY")[i % 2], games=i)
    ctx = context(snap)
    r = MatchupSimulator(ctx, seed=8).simulate(1, 2, mp, n=20_000)
    quick = MatchupModel(ctx, season_windows(ctx)).p_win(1, 2, mp)
    assert r["teams"][0]["win_prob"] + r["tie_prob"] / 2 == pytest.approx(quick, abs=0.03)


def _form(**projection) -> list[float]:
    """How a questionable player should do each day he might play, with parts of his projection replaced."""
    snap = make_snapshot()
    out(snap, status="DAY_TO_DAY")
    proj = ProjectionEngine(snap, model=None).project_all()
    for name, value in projection.items():
        setattr(proj["1"], name, value)
    return list(AnalysisContext(snap, proj).form("1").values())


def test_a_questionable_player_is_still_working_his_way_back_from_his_last_absence():
    first, usual = _form(back_from=20, games_back=1), _form()
    assert first[0] < 0.97 * usual[0] and first[-1] == pytest.approx(usual[-1], rel=0.01)


def test_a_young_player_keeps_climbing_once_hes_back():
    assert _form(climb=0.3)[-1] > 1.1 * _form()[-1]


def test_a_teammates_lift_fades_as_the_star_comes_back():
    snap = make_snapshot()
    team = snap.players["1"].pro_team
    mate = next(p for p in snap.players if p != "1" and snap.players[p].pro_team == team)
    days = out(snap, games=5)
    lift = context(snap).teammates(mate)
    assert min(lift[d] for d in days[1:5]) > lift[days[6]] > lift[days[12]] > lift.get(days[40], 1.0)


def test_a_day_to_day_star_lifts_his_teammates_on_opening_night():
    """Before the season nobody has missed a game, so only his listing says he may sit."""
    def tonight(status: str) -> float:
        snap = make_snapshot(injured={"1": status})
        team = snap.players["1"].pro_team
        mate = next(p for p in snap.players if p != "1" and snap.players[p].pro_team == team)
        ctx = context(snap)
        return ctx.teammates(mate).get(min(ctx.team_days[team]), 1.0)

    assert tonight("OUT") > tonight("DAY_TO_DAY") > tonight("ACTIVE")


def _unused(status: str = "ACTIVE", owned: float = 0.0, rostered: bool = False) -> tuple[AnalysisContext, str]:
    """A player who hasn't been in any of his team's 20 games, and one of his teammates."""
    snap = make_snapshot()
    snap.current_period = 41
    pid = "1" if rostered else next(p.id for p in snap.free_agents())
    snap.players[pid].injury_status, snap.players[pid].ownership_pct = status, owned
    return context(snap), pid


def test_only_a_player_nobody_wants_is_out_of_the_rotation():
    """A star cleared to return today has missed as many games as a player his team never uses."""
    ctx, pid = _unused()
    assert ctx._out_of_rotation(pid)
    for kept in ({"rostered": True}, {"owned": 45.0}, {"status": "OUT"}):
        ctx, pid = _unused(**kept)
        assert not ctx._out_of_rotation(pid), kept


def test_a_traded_player_can_have_played_more_games_than_his_new_team():
    assert season_availability(0.7, 30, 25) == season_availability(0.7, 30, 30) > season_availability(0.7, 25, 30)


def test_a_players_games_for_his_old_team_arent_absences_from_his_new_one():
    snap = make_snapshot()
    snap.current_period = 41
    p = snap.players["1"]
    old = next(t for t in ("BOS", "LAL", "DEN", "MIA") if t != p.pro_team)
    days = [d for d, teams in sorted(snap.schedule.games.items()) if d < 41 and old in teams]
    p.recent_games = [GameLog(season=2027, period=d, team=old, minutes=30.0, stats={"PTS": 20.0}) for d in days]
    ctx = context(snap)
    assert not ctx._out_of_rotation("1") and ctx.p_play("1")[min(ctx.p_play("1"))] > 0.5


# -- what it does to a roster --------------------------------------------------------------------------

def _good_free_agents(snap, n: int = 4) -> list[str]:
    """Makes ``n`` free agents as good as the best player on team 2, so there is somebody worth picking up."""
    ids = [p.id for p in snap.free_agents()][:n]
    for pid in ids:
        snap.players[pid].history = snap.players["14"].history
    return ids


def _full_team(status: str = "OUT", games: int = 9, good: int = 4) -> AnalysisContext:
    """Team 1 with every active spot taken and Player 1 in its IR slot, out for ``games`` games. It signed Player 40,
    one of ``good`` free agents worth having."""
    snap = make_snapshot()
    out(snap, status=status, games=games)
    snap.team(1).roster[0].slot = "IR"
    _good_free_agents(snap, good)
    snap.team(1).roster.append(RosterEntry(player_id="40"))
    snap.players["40"].fantasy_team_id = 1
    return context(snap)


def test_this_week_is_the_same_with_and_without_the_season_rule():
    """The season rule (streamers count as a pickup) starts with the next matchup, whoever comes off IR."""
    for games in (1, 2, 9):
        ctx = _full_team(games=games)
        windows = team_windows(ctx)
        season = season_windows(ctx, windows)
        assert all(season[t].by_mp[1] == pytest.approx(windows[t].by_mp[1]) for t in windows)


def _worth(ctx: AnalysisContext, value: float) -> tuple[str, dict[int, float]]:
    """Player 1 of a full team worth ``value`` a game once he's off IR: who goes then, and his chance of still being
    on the team by day."""
    ctx.value_pg["1"] = value
    ctx._ros_value.clear()
    returns = ctx.returns(1, ctx.team_roster(1))
    (gone, (_, back)), = returns.cuts.items()
    assert back == "1"
    return gone, ctx.stays(gone, returns)


def test_a_full_team_drops_someone_only_once_the_injured_player_is_back():
    ctx = _full_team(games=2)
    gone, stays = _worth(ctx, 60.0)
    week, back = ctx.matchup_days(1), ctx.returned("1")
    assert gone != "1" and 0 < stays[week[-1]] < 1
    # This week one of the two is on the team, never both. Later both are if one of the other seven is out by then.
    assert [stays[d] for d in week] == pytest.approx(1 - back[: len(week)])
    assert list(stays.values()) == pytest.approx(1 - back * (1 - ctx.hurt_later(7)[1]))
    res = ctx.project_window(ctx.team_roster(1), team_id=1)
    assert res.games[gone] == pytest.approx(sum(q * stays[d] for d, q in ctx.p_play(gone).items() if d in stays))


def test_an_injured_player_who_would_be_the_one_to_go_adds_nothing():
    """The games he might play before the day he's likelier back than not used to count, at no cost. In a trade that
    made a team drop a healthy player and keep one it would drop next."""
    ctx = _full_team(games=2)
    gone, stays = _worth(ctx, 0.1)
    roster, week = ctx.team_roster(1), ctx.matchup_days(1)
    assert gone == "1" and not any(stays[d] for d in week)
    with_him, without = (ctx.project_window(r, week, team_id=1) for r in (roster, [p for p in roster if p != "1"]))
    assert with_him.mean == pytest.approx(without.mean) and "1" not in with_him.games
    # Later on he's the one who plays while somebody else is out.
    assert list(stays.values()) == pytest.approx(ctx.hurt_later(8)[1])


def test_a_return_that_isnt_likely_costs_a_spot_when_it_happens():
    snap = make_snapshot()
    snap.team(1).roster[0].slot = "IR"
    _good_free_agents(snap)
    snap.team(1).roster.append(RosterEntry(player_id="40"))
    snap.players["40"].fantasy_team_id = 1
    snap.players["1"].injury_status = "OUT"
    proj = ProjectionEngine(snap, model=None).project_all()
    proj["1"].fp_pg, proj["1"].chance_back = 60.0, [min(0.01 * k, 0.3) for k in range(90)]
    ctx = AnalysisContext(snap, proj)
    returns = ctx.returns(1, ctx.team_roster(1))
    assert returns.cuts == {}  # nobody it should expect to drop
    (weakest,) = returns.on(ctx.days[0])
    assert ctx.stays(weakest, returns)[ctx.days[-1]] == pytest.approx(1 - 0.3 * (1 - ctx.hurt_later(7)[1, -1]))


@pytest.mark.parametrize("ir_slots", [1, 2])
def test_two_injured_players_free_as_many_spots_as_there_are_ir_slots(ir_slots):
    snap = make_snapshot()
    snap.settings.roster_slots["IR"] = ir_slots
    _good_free_agents(snap)
    for pid in ("40", "41")[:ir_slots]:
        snap.team(1).roster.append(RosterEntry(player_id=pid))
        snap.players[pid].fantasy_team_id = 1
    for pid, games in (("1", 2), ("2", 6)):
        out(snap, pid, games=games)
    ctx = context(snap)
    ctx.value_pg.update({"1": 60.0, "2": 50.0})
    ctx._ros_value.clear()
    returns = ctx.returns(1, ctx.team_roster(1))
    one, two = ctx.returned("1"), ctx.returned("2")
    both_back, both_out = one * two, (1 - one) * (1 - two)
    left = [np.array(list(ctx.stays(p, returns).values())) for p in returns.on(ctx.days[0])]
    others = [ctx.hurt_later(n) for n in (6, 7)]  # and somebody else on the team can be hurt by then
    if ir_slots == 1:  # with one of them still out the other's spot is safe: he's the one on IR
        assert len(left) == 1 and left[0] == pytest.approx(1 - both_back * (1 - others[0][1]))
    else:
        assert len(left) == 2 and left[1] == pytest.approx(1 - both_back * (1 - others[0][1]))
        assert left[0] == pytest.approx(both_out + (1 - both_out - both_back) * others[1][1] + both_back * others[1][2])


def test_there_is_only_as_much_extra_room_as_ir_slots():
    """Two pickups for one IR slot: however many teammates get hurt later on, one of the extra players never fits."""
    ctx = context(make_snapshot())
    two = pickup_pool(ctx)[:2]
    returns = ctx.returns(1, ctx.team_roster(1) + two, joins=dict.fromkeys(two, next_matchup_day(ctx)))
    last = ctx.days[-1]
    chances = sorted(ctx.stays(p, returns)[last] for p in returns.on(last))
    assert chances == [0, pytest.approx(ctx.hurt_later(8)[1, -1])]


def test_a_team_over_its_limit_today_drops_someone_for_good():
    snap = make_snapshot()
    snap.settings.roster_slots["IR"] = 2
    out(snap, games=30)
    snap.team(1).roster[0].slot = "IR"
    for pid in _good_free_agents(snap, 2):  # nine healthy players for eight spots
        snap.team(1).roster.append(RosterEntry(player_id=pid))
        snap.players[pid].fantasy_team_id = 1
    ctx = context(snap)
    ctx.value_pg["1"] = 0.1  # dropping the player on IR wouldn't make the room
    ctx._ros_value.clear()
    roster = ctx.team_roster(1)
    returns = ctx.returns(1, roster)
    (gone, day), = [(p, day) for p, (day, back) in returns.cuts.items() if back is None]
    assert gone != "1" and day == snap.current_period and not any(ctx.stays(gone, returns).values())
    players, days = MatchupSimulator(ctx, seed=1)._plan(roster, ctx.matchup_days(1), set(), team_id=1)
    assert days and all(players[i].pid != gone for d in days for i in d.cands)
    parts = ("starters", "bench", "no_game", "out", "played")
    listed = [p["player_id"] for d in lineup_plan(ctx, 1) for part in parts for p in d[part]]
    assert listed and gone not in listed


def test_somebody_is_nearly_always_out_later_on():
    """The chance of an IR slot in use from the next matchup on: none of today's healthy players is on IR this week."""
    ctx = context(make_snapshot())
    week, chance = len(ctx.matchup_days(1)), ctx.hurt_later(13)[1]
    assert not chance[:week].any() and 0.7 < chance[week] < 0.9 < chance[-1] < 1
    assert list(chance) == sorted(chance)
    assert (ctx.hurt_later(5)[1] <= chance).all() and not ctx.hurt_later(0)[1].any()
    one = ctx.hurt_later(1)[1]  # each player's own chance
    assert ctx.hurt_later(2)[1] == pytest.approx(1 - (1 - one) ** 2)


def test_an_open_ir_slot_counts_as_a_pickup_while_somebody_is_out():
    snap = make_snapshot()
    ctx = context(snap)
    roster = ctx.team_roster(1)  # eight healthy players for eight spots, and an open IR slot
    r = season_roster(ctx, 1, roster)
    extra = pickup_pool(ctx)[0]
    assert r.spare == [extra] and not r.fills and r.joins[extra] == next_matchup_day(ctx)
    returns = ctx.returns(1, r.roster, r.leaves, r.joins)
    assert not returns.cuts and not returns.on(ctx.days[0])  # nobody to drop, and this week is as it was
    (weakest,), chance = returns.on(ctx.days[-1]), ctx.hurt_later(8)[1]
    stays = ctx.stays(weakest, returns)
    assert [stays[d] for d in ctx.days if d >= r.joins[extra]] == pytest.approx(chance[chance > 0])
    with_him, without = season_windows(ctx)[1], ctx.project_window(roster, team_id=1)
    assert with_him.by_mp[1] == pytest.approx(without.by_mp[1]) and with_him.mean > without.mean
    snap.settings.roster_slots["IR"] = 0
    assert not season_roster(AnalysisContext(snap, ctx.proj), 1, roster).spare


def test_whoever_sits_in_the_ir_slot_all_season_takes_that_away():
    ctx = _full_team(games=30, good=1)
    ctx.value_pg["1"] = 60.0
    ctx._ros_value.clear()
    r = season_roster(ctx, 1, ctx.team_roster(1))
    assert not r.spare and not r.spots  # worth the slot
    ctx.value_pg["1"] = 1.0
    ctx._ros_value.clear()
    r = season_roster(ctx, 1, ctx.team_roster(1))
    pickup = pickup_pool(ctx)[0]
    assert r.spare == [pickup] and r.spots == [("1", pickup)]  # a pickup does more with it
    moves = streaming_moves(ctx, 1, mp=2)["moves"]
    assert moves and all(m["drop"] != "1" for m in moves)  # dropping him opens the IR slot, not a spot


def test_the_simulator_and_the_projection_agree_on_a_later_week():
    ctx = _full_team(games=4, good=1)
    gone, _ = _worth(ctx, 60.0)
    r = season_roster(ctx, 1, ctx.team_roster(1))
    for mp in (2, 5):
        days = ctx.matchup_days(mp)
        sim = MatchupSimulator(ctx, seed=4)
        players, plans = sim._plan(r.roster, days, set(), 1, r.leaves, r.joins)
        totals, _, _, games, _ = sim._simulate_team(players, plans, 40_000)
        week = ctx.project_window(r.roster, days, team_id=1, leaves=r.leaves, joins=r.joins)
        assert (totals @ ctx.w_fp).mean() == pytest.approx(week.mean, rel=0.015)
        assert dict(zip([p.pid for p in players], games)) == pytest.approx({p.pid: week.games.get(p.pid, 0.0) for p in players}, abs=0.03)
        assert 0 < week.games[gone] < ctx.expected_games(gone, days)


@pytest.mark.parametrize("value", [0.1, 60.0])
def test_the_simulator_drops_someone_only_when_the_injured_player_is_back(value):
    """Its runs and the projection agree on who plays how much, in the week an injured player might return."""
    ctx = _full_team(games=1)
    gone, _ = _worth(ctx, value)
    roster, days = ctx.team_roster(1), ctx.matchup_days(1)
    sim = MatchupSimulator(ctx, seed=3)
    players, plans = sim._plan(roster, days, set(), 1)
    totals, _, _, games, _ = sim._simulate_team(players, plans, 40_000)
    week = ctx.project_window(roster, days, team_id=1)
    assert (totals @ ctx.w_fp).mean() == pytest.approx(week.mean, rel=0.01)
    assert dict(zip([p.pid for p in players], games)) == pytest.approx({p.pid: week.games.get(p.pid, 0.0) for p in players}, abs=0.02)
    assert week.games.get(gone, 0.0) < ctx.expected_games(gone, days)


def test_the_lineup_plan_covers_the_days_around_a_return():
    ctx = _full_team(games=1)
    gone, stays = _worth(ctx, 60.0)
    plan = lineup_plan(ctx, 1)
    shown = {day["period"]: {s["player_id"]: s["projected"] for s in day["starters"] + day["bench"]} for day in plan}
    his = {d: row[gone] / (ctx.proj[gone].fp_pg * ctx.form(gone).get(d, 1.0)) for d, row in shown.items() if gone in row}
    assert his and his == pytest.approx({d: ctx.p_play(gone)[d] * stays[d] for d in his})


def test_a_pickup_says_who_else_goes_when_the_injured_player_returns():
    ctx = _full_team()
    base = ctx.project_window(ctx.team_roster(1), team_id=1)
    (gone, (_, back)), = base.cuts.items()
    assert back == "1"
    move = add_drop_moves(ctx, 1, base)[0]
    # The player who'd have gone then makes room for the pickup, which leaves Player 1 as the weakest when he's back.
    unless = ", unless somebody else is out by then"
    assert (move["drop"], move["also"]) == (gone, "Player 1 goes as soon as he's off IR" + unless)
    ctx.value_pg["1"] = 60.0
    ctx._ros_value.clear()
    base = ctx.project_window(ctx.team_roster(1), team_id=1)
    also = add_drop_moves(ctx, 1, base)[0]["also"]
    assert also.endswith(" goes when Player 1 comes off IR" + unless) and "Player 1 goes" not in also


def test_a_player_waiting_for_the_ir_slot_isnt_said_to_come_off_it():
    """Two are hurt with one IR slot. The second takes it when the first is back, so it's his own return that leaves a
    full team one over."""
    ctx = _full_team(games=1)
    out(ctx.s, "2", games=20)
    ctx.s.team(1).roster.pop()  # a spot for a pickup
    ctx = context(ctx.s)
    move = add_drop_moves(ctx, 1, ctx.project_window(ctx.team_roster(1), team_id=1))[0]
    assert move["drop"] is None and " Player 2 is back, unless somebody else is out by then" in move["also"]
    assert "IR" not in move["also"]


def test_a_healthy_player_left_in_the_ir_slot_is_pointed_out():
    ctx = _full_team("ACTIVE", games=0)
    windows = team_windows(ctx)
    issue = next(i for i in diagnose(ctx, 1, windows[1], windows) if i["kind"] == "ir_slot")
    assert issue["player_id"] == "1" and "someone has to go" in issue["detail"]
    still_out = _full_team()
    windows = team_windows(still_out)
    assert all(i["kind"] != "ir_slot" for i in diagnose(still_out, 1, windows[1], windows))


def test_an_injured_free_agent_is_never_the_pickup():
    """Not the typical one a spot counts as, not the level a player is measured against, not a streamer."""
    snap = make_snapshot()
    *hurt, fine = _good_free_agents(snap)
    for pid, status, games in zip(hurt, ("OUT", "OUT", "DAY_TO_DAY"), (0, 9, 6)):
        out(snap, pid, status, games)
    ctx = context(snap)
    healthy = healthy_free_agents(ctx)
    assert fine in healthy and not set(hurt) & set(healthy)
    assert set(pickup_pool(ctx)) < set(healthy)
    assert {m["add"] for m in streaming_moves(ctx, 2, limit=30)["moves"]} == {fine}


# -- what it does to a trade --------------------------------------------------------------------------

def test_a_trade_says_how_long_the_injured_player_should_be_out():
    snap = make_snapshot()
    out(snap, "9", games=10)
    ctx = context(snap)
    side = TradeEvaluator(ctx).evaluate(1, 2, ["1"], ["9"])["sides"][0]
    assert any(r.startswith("Player 9 is likely out for about ") for r in side["risks"])


def test_a_trade_isnt_blamed_for_a_drop_the_team_faced_anyway():
    ctx = _full_team(games=2)
    gone, _ = _worth(ctx, 60.0)
    give = next(p for p in ctx.team_roster(1) if p not in ("1", gone))
    side = TradeEvaluator(ctx).evaluate(1, 2, [give], ["14"])["sides"][0]
    assert gone in ctx.roster_cuts(1, [*(p for p in ctx.team_roster(1) if p != give), "14"])
    assert side["return_drops"] == []


def test_a_later_return_is_worth_less():
    def gain(games: int) -> float:
        snap = make_snapshot()
        if games:
            out(snap, "9", games=games)
        return TradeEvaluator(context(snap)).evaluate(1, 2, ["1"], ["9"])["sides"][0]["delta_ros"]

    healthy, soon, later = gain(0), gain(4), gain(25)
    assert healthy > soon > later


# -- injury notes -------------------------------------------------------------------------------------

SEASON = "the season"


@pytest.mark.parametrize("note,weeks", [
    ("Smith won't play for the rest of the season.", SEASON),
    ("Smith will not play the rest of the season after surgery", SEASON),
    ("Smith won't return for the remainder of the 2026-27 season", SEASON),
    ("Smith isn't expected to return this season.", SEASON),
    ("Smith isn\u2019t expected to play again this season", SEASON),
    ("Smith is unlikely to play again this season", SEASON),
    ("Smith (Achilles) is expected to miss the entire 2026-27 campaign.", SEASON),
    ("Smith underwent season-ending surgery on his left wrist", SEASON),
    ("Smith announced on his social media that he's stepping away from basketball.", SEASON),
    ("Smith announced his retirement from the NBA on Friday.", SEASON),
    ("Smith has retired. He won't be with the team.", SEASON),
    ("Smith, who remains away from the team, is considering retirement, ESPN reported Wednesday.", None),
    ("Smith said he's retiring after the season but will play Friday.", None),
    ("Smith isn't retiring and is out Friday.", None),
    ("Smith has retired from international play and is questionable for Friday.", None),
    ("Smith stepped away from the team for personal reasons.", None),
    ("Smith is stepping away from basketball for two weeks.", 2),
    ("Smith will undergo season-ending surgery next week", SEASON),
    ("Smith suffered a season-ending knee injury Friday", SEASON),
    ("Smith is not expected to miss the rest of the season", None),
    ("Smith isn't expected to be out for the season", None),
    ("Smith doesn't expect to miss the rest of the season", None),
    ("Smith has been ruled out for the season opener.", None),
    ("Smith is out for the season-opening game", None),
    ("Smith (ankle) is out for the season opener, but will be re-evaluated in two weeks", 2),
    ("Smith (knee), who underwent season-ending surgery last February, won't play Friday.", None),
    ("Smith had season-ending surgery last season and is out Friday.", None),
    ("Smith, who missed the rest of the season last year with a knee injury, is out Friday.", None),
    ("Smith, who missed the entire 2025-26 season, is out Friday.", None),
    ("Smith hasn't played in three weeks.", None),
    ("Smith has not played in over three weeks", None),
    ("Smith hasn\u2019t practiced in two weeks and is out Friday", None),
    ("Smith won't play for three weeks", 3),
    ("Smith will not practice for at least two weeks", 2),
    ("Smith hasn't played since Dec. 1 and will miss another three weeks", 3),
    ("Smith hasn't played since Dec. 1 and is expected to miss three weeks", 3),
    ("Smith will return Friday after a three-week absence.", None),
    ("Smith is nearing a return after a six-week absence.", None),
    ("Smith returned from a two-week layoff", None),
    ("Smith faces a four-week absence", 4),
    ("Smith's sprain will mean an absence of 3 weeks", 3),
    ("Smith is facing a 4-6 week absence", 5),
    ("Smith participated in practice for the first time in three weeks but is out Friday.", None),
    ("Smith practiced for the first time in more than two months", None),
    ("Smith is eight months post-surgery.", None),
    ("Smith, who is 10 weeks post-op, is out Friday", None),
])
def test_notes_tell_time_served_from_time_to_come(note, weeks):
    got = games_from_injury_note(note, 60)
    want = 60 if weeks == SEASON else weeks and weeks * 7 * 82 / 174
    assert (got and got[0]) == (want and pytest.approx(want))
