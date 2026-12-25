"""Cases built to fool the numbers: each is a trade or a player a careless formula gets wrong, and says what the
right answer has to look like. Plus a few with an answer known in advance."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from factories import make_snapshot
from fbb.context import AnalysisContext
from fbb.improve import team_report
from fbb.matchup_sim import MatchupSimulator
from fbb.models import GameLog, RosterEntry, ScoringSettings
from fbb.projections import ProjectionEngine
from fbb.rosters import pickup_pool, season_windows
from fbb.strength import MatchupModel, league_strength, team_windows
from fbb.trades import DROP_CHOICES, TradeEvaluator, apply_trade
from fbb.uncertainty import GRADES

NINE_CAT = ["FG%", "FT%", "3PM", "REB", "AST", "STL", "BLK", "TO", "PTS"]


def league(change=lambda snap, proj: None, categories: bool = False, **kwargs) -> AnalysisContext:
    """A test league after ``change`` has edited its players and projections."""
    snap = make_snapshot(**kwargs)
    if categories:
        snap.settings.scoring = ScoringSettings(kind="categories", categories=NINE_CAT)
    proj = ProjectionEngine(snap, model=None).project_all()
    change(snap, proj)
    return AnalysisContext(snap, proj)


def alike(snap, proj, one: str, other: str) -> None:
    """Makes ``other`` the same player as ``one`` in everything but his name and his fantasy team."""
    a, b = snap.players[one], snap.players[other]
    b.pro_team, b.positions, b.eligible_slots, b.age = a.pro_team, a.positions, a.eligible_slots, a.age
    keep = proj[other].name
    proj[other] = type(proj[one])(**{**vars(proj[one]), "player_id": other, "name": keep})


def side(ctx: AnalysisContext, give: str, get: str, team: int = 1, partner: int = 2) -> dict:
    return TradeEvaluator(ctx).evaluate(team, partner, [give], [get])["sides"][0]


def first_of(team: int) -> str:
    """The factory numbers players by team, eight a team."""
    return str((team - 1) * 8 + 1)


# -- answers known in advance -------------------------------------------------------------------------

@pytest.mark.parametrize("categories", [False, True])
def test_trading_a_player_for_his_double_changes_nothing(categories):
    ctx = league(lambda s, p: alike(s, p, first_of(1), first_of(2)), categories)
    s = side(ctx, first_of(1), first_of(2))
    assert s["delta_ros"] == pytest.approx(0, abs=1e-6)
    assert s["grade"] == "fair" and s["p_gain"] == pytest.approx(0.5, abs=1e-6)
    assert s["after_title_odds"] == pytest.approx(s["before_title_odds"], abs=0.02)


@pytest.mark.parametrize("categories", [False, True])
def test_two_teams_with_the_same_players_are_a_coin_flip(categories):
    def twins(snap, proj):
        for i in range(8):
            alike(snap, proj, str(i + 1), str(i + 9))

    ctx = league(twins, categories)
    assert MatchupModel(ctx, {t: ctx.project_window(ctx.team_roster(t), team_id=t) for t in (1, 2)}).p_win(
        1, 2, 1) == pytest.approx(0.5, abs=0.01)
    r = MatchupSimulator(ctx, seed=5).simulate(1, 2, 1, n=8000)
    assert r["teams"][0]["win_prob"] + r["tie_prob"] / 2 == pytest.approx(0.5, abs=0.02)


def test_a_trade_reads_the_same_from_either_side():
    ctx = league()
    ev = TradeEvaluator(ctx)
    ab = {s["team_id"]: s for s in ev.evaluate(1, 2, ["1"], ["10"])["sides"]}
    ba = {s["team_id"]: s for s in ev.evaluate(2, 1, ["10"], ["1"])["sides"]}
    for t in (1, 2):
        for key in ("delta_ros", "p_gain", "grade", "after_title_odds"):
            assert ab[t][key] == ba[t][key]


# -- the traps ----------------------------------------------------------------------------------------

def test_a_star_who_rarely_plays_is_worth_less_than_a_good_player_who_does():
    star, steady = first_of(1), first_of(2)

    def change(snap, proj):
        alike(snap, proj, star, steady)
        proj[star].fp_pg, proj[star].availability = 40.0, 0.45
        proj[steady].fp_pg, proj[steady].availability = 33.0, 0.95

    ctx = league(change)
    assert ctx.proj[star].fp_pg > ctx.proj[steady].fp_pg and ctx.ros_value(star) < ctx.ros_value(steady)
    assert side(ctx, star, steady)["delta_ros"] > 0
    partner = side(ctx, steady, star, team=2, partner=1)
    assert partner["delta_ros"] < 0
    assert any("projects to play" in r for r in partner["risks"])


def _with_games(pid: str, games: int, minutes: float, scale: float) -> AnalysisContext:
    """``pid``'s last ``games`` games at ``minutes``, his other numbers ``scale`` times a usual line."""
    def change(snap, _):
        line = {"PTS": 18, "REB": 7, "AST": 4, "STL": 1, "BLK": 1, "TO": 2, "FGM": 7, "FGA": 15, "FTM": 3, "FTA": 4, "3PM": 1,
                "3PA": 4, "PF": 2}
        snap.current_period = 2 * games + 1
        snap.players[pid].recent_games = [
            GameLog(period=2 * i + 1, season=2027, date=date(2026, 10, 19) + timedelta(days=2 * i), minutes=minutes,
                    team=snap.players[pid].pro_team, stats={k: v * scale for k, v in line.items()}) for i in range(games)]

    snap = make_snapshot()
    change(snap, None)
    return AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())


def test_a_hot_week_moves_a_projection_only_part_of_the_way():
    usual = league().proj["1"]
    ctx = _with_games("1", 4, usual.mpg, 2.0)
    hot, scored = ctx.proj["1"], ctx.scoring.fantasy_points(ctx.s.players["1"].recent_games[0].stats)
    assert scored > 1.4 * usual.fp_pg  # he really is far above his level
    assert usual.fp_pg < hot.fp_pg < usual.fp_pg + 0.4 * (scored - usual.fp_pg)


def test_a_bigger_role_that_lasts_does_move_it():
    low = min(league().proj.values(), key=lambda p: p.mpg)
    after = _with_games(low.player_id, 20, low.mpg + 12, 1.2).proj[low.player_id]
    assert after.mpg > low.mpg + 7


def test_a_trade_that_swaps_one_category_for_another_shows_both_halves():
    big, guard = first_of(1), first_of(2)

    def change(snap, proj):
        alike(snap, proj, big, guard)
        for pid, reb, blk, ast, tpm in ((big, 13.0, 2.6, 1.0, 0.0), (guard, 3.0, 0.2, 9.0, 3.4)):
            proj[pid].per_game = {**proj[pid].per_game, "REB": reb, "BLK": blk, "AST": ast, "3PM": tpm, "3PA": tpm * 2.7}

    s = side(league(change, categories=True), big, guard)
    moves = {c["category"]: c["delta"] for c in s["categories"]}
    assert moves["AST"] > 0.05 and moves["3PM"] > 0.05 and moves["REB"] < -0.05 and moves["BLK"] < -0.05
    assert s["delta_per_week"] == pytest.approx(sum(moves.values()), abs=1e-6)
    assert any("AST" in x for x in s["advantages"]) and any("BLK" in x for x in s["disadvantages"])


def test_piling_onto_a_category_already_won_is_worth_little():
    """The same shot blocker for the same player, to a team that already wins blocks and to one that's in the race."""
    def gain(team_blocks: float) -> float:
        def change(snap, proj):
            alike(snap, proj, first_of(1), first_of(2))
            for pid in [str(i) for i in range(2, 9)]:
                proj[pid].per_game = {**proj[pid].per_game, "BLK": proj[pid].per_game["BLK"] * team_blocks}
            proj[first_of(2)].per_game = {**proj[first_of(2)].per_game, "BLK": 3.0}

        s = side(league(change, categories=True), first_of(1), first_of(2))
        return next(c["delta"] for c in s["categories"] if c["category"] == "BLK")

    assert gain(4.0) < 0.5 * gain(1.0)


def test_equal_players_with_different_outlooks_arent_an_equal_trade():
    """The same player, except that one is out for his next ten games."""
    well, hurt = first_of(1), first_of(2)

    def change(snap, proj):
        alike(snap, proj, well, hurt)
        proj[hurt].games_out = 10.0

    s = side(league(change), well, hurt)
    assert s["delta_ros"] < 0 and s["delta_this_week"] < 0
    # It costs his next games, not the season: the loss is over early.
    assert s["delta_near_per_week"] < s["delta_per_week"] < 0
    assert any("expected to miss" in r for r in s["risks"])


def test_more_games_left_are_worth_more_at_the_same_average():
    few, many = first_of(1), first_of(2)

    def change(snap, proj):
        alike(snap, proj, few, many)
        snap.players[many].pro_team = proj[many].pro_team = "ZZZ"
        for d in range(1, 120):  # plays on the days his double does, and on every third day besides
            if snap.players[few].pro_team in snap.schedule.games[d] or d % 3 == 0:
                snap.schedule.games[d] = [*snap.schedule.games[d], "ZZZ"]

    ctx = league(change)
    assert ctx.expected_games(many) > 1.15 * ctx.expected_games(few)
    assert side(ctx, few, many)["delta_ros"] > 0


def test_better_waivers_make_two_for_one_worth_more():
    """The roster spot a 2-for-1 opens is worth what the league's waivers offer."""
    def delta(level: float) -> float:
        def change(snap, proj):
            for p in snap.free_agents():
                proj[p.id].fp_pg = level

        ctx = league(change)
        return TradeEvaluator(ctx).evaluate(1, 2, ["1", "2"], [first_of(2)])["sides"][0]["delta_ros"]

    assert delta(24.0) > delta(8.0) + 50


def test_no_verdict_is_surer_than_the_players_allow():
    """Every one-for-one in the league: the label follows the chance, and nobody is told a trade can't go wrong."""
    ctx = league()
    ev = TradeEvaluator(ctx)
    for give in ctx.team_roster(1):
        for get in ctx.team_roster(2):
            for s in ev.evaluate(1, 2, [give], [get], with_sim=False)["sides"]:
                assert s["grade"] in GRADES
                p = s["p_gain"]
                assert 0.01 < p < 0.99
                if s["grade"] == "fair":
                    assert abs(s["delta_pct"]) < 0.01 or 0.4 < p < 0.6
                else:
                    assert (p > 0.5) == (s["delta_ros"] > 0) and max(p, 1 - p) >= 0.6
                assert s["range_low_per_week"] < s["delta_per_week"] < s["range_high_per_week"]


# -- the pages agree ----------------------------------------------------------------------------------

@pytest.mark.parametrize("categories", [False, True])
def test_a_better_player_never_lowers_a_teams_numbers(categories):
    """One player gets 30% better at everything good: his team's rank score, odds and output all rise."""
    def better(snap, proj):
        pr = proj["1"]
        pr.fp_pg *= 1.3
        good = ("PTS", "REB", "AST", "STL", "BLK", "3PM", "FGM", "FTM")
        pr.per_game = {k: v * (1.3 if k in good else 1.0) for k, v in pr.per_game.items()}
        pr.per_game["FGA"], pr.per_game["FTA"] = (max(pr.per_game[a], pr.per_game[m] * 1.05) for a, m in (("FGA", "FGM"), ("FTA", "FTM")))

    was, now = ({t.team_id: t for t in league_strength(league(c, categories))}[1] for c in (lambda s, p: None, better))
    assert now.power_score > was.power_score and now.ros_score > was.ros_score
    assert now.title_odds >= was.title_odds and now.proj_wins > was.proj_wins


# -- roster spots -------------------------------------------------------------------------------------

def _hurt(*players: tuple[str, int]):
    """Each (player, games) listed OUT and expected to miss that many."""
    def change(snap, proj):
        for pid, games in players:
            snap.players[pid].injury_status, proj[pid].games_out = "OUT", games
    return change


LOSSES = set(GRADES[4:])


@pytest.mark.parametrize("categories", [False, True])
def test_a_free_player_is_never_a_loss_nor_giving_one_away_a_gain(categories):
    """A team can always drop him. Two hurt players a team, with one IR slot between them, is where this went wrong."""
    hurt = [(str((t - 1) * 8 + i), 4 + 9 * i) for t in range(1, 5) for i in (2, 5)]
    ctx = league(_hurt(*hurt), categories)
    ev = TradeEvaluator(ctx)
    for t in (1, 2):
        for other in range(1, 5):
            for pid in ctx.team_roster(other):
                if other == t:
                    assert ev._side(t, [pid], [], ev.pool)[0].delta_ros <= 0, ctx.proj[pid].name
                else:
                    assert ev._side(t, [], [pid], ev.pool)[0].delta_ros >= 0, ctx.proj[pid].name


@pytest.mark.parametrize("categories", [False, True])
@pytest.mark.parametrize("ir", ["empty", "taken", "none"])
@pytest.mark.parametrize("open_spot", [False, True])
def test_a_star_whos_out_costs_no_more_than_a_pickup(categories, ir, open_spot):
    """Free, or for a player no better than waivers. With the IR slot empty this charged his team a whole roster spot
    for the rest of the season: -74 points a week for a star who costs nothing."""
    star, weak = first_of(2), "2"

    def change(snap, proj):
        proj[star].games_out, snap.players[star].injury_status = 60.0, "OUT"
        proj[weak].fp_pg *= 0.1
        proj[weak].per_game = {k: v * 0.1 for k, v in proj[weak].per_game.items()}
        if ir == "none":
            snap.settings.roster_slots["IR"] = 0
        hurt = next(p for p in snap.players.values() if p.fantasy_team_id is None)
        if ir == "taken":
            hurt.fantasy_team_id, hurt.injury_status, proj[hurt.id].games_out = 1, "OUT", 60.0
            snap.team(1).roster.append(RosterEntry(player_id=hurt.id, slot="IR"))
        if open_spot:
            gone = snap.team(1).roster.pop(7).player_id
            snap.players[gone].fantasy_team_id = None

    ev = TradeEvaluator(league(change, categories))
    free, _ = ev._side(1, [], [star], ev.pool)
    swap, _ = ev._side(1, [weak], [star], ev.pool)
    assert free.grade not in LOSSES and swap.grade not in LOSSES
    # He sits in the empty IR slot, so the spot of the player who left goes to a pickup. An open spot had one already.
    assert not free.auto_adds and len(swap.auto_adds) == int(ir == "empty")


def test_a_named_drop_is_a_player_the_team_has_and_has_to_lose():
    """The season's numbers count open spots and weak players as pickups. Those aren't on the team, so they can't be who
    goes when an injured player returns, and an open spot means nobody does."""
    back = first_of(2)

    def change(snap, proj):
        snap.players[back].injury_status, proj[back].games_out = "OUT", 12.0
        for pid in ("3", "4", "5"):
            proj[pid].fp_pg = 1.0  # below a typical pickup, so each counts as one

    ctx = league(change)
    side = TradeEvaluator(ctx)._side(1, ["2"], [back], pickup_pool(ctx))[0]
    have = {*ctx.team_roster(1), back, *side.auto_adds}
    assert len(side.return_drops) == 1 and side.return_drops[0][0] in have and side.return_drops[0][1] == back
    ctx.s.team(1).roster.pop(7)  # and with a spot open, there's room for him
    side = TradeEvaluator(ctx)._side(1, ["2"], [back], pickup_pool(ctx))[0]
    assert side.open_spot_adds and side.return_drops == []


def test_a_drop_never_goes_to_waste_on_an_injured_player():
    """Cutting the one player who can sit in the IR slot frees no spot, so the team would have to cut another too."""
    ctx = league(_hurt((first_of(1), 60)))
    roster = ctx.team_roster(1)
    assert min(roster, key=ctx.ros_value) == first_of(1)  # the lowest value on the team
    _, drops, _ = apply_trade(ctx, 1, [roster[1]], ctx.team_roster(2)[:3])
    assert len(drops) == 1 and drops != [first_of(1)]


@pytest.mark.parametrize("categories", [False, True])
def test_a_full_team_drops_whoever_it_misses_least(categories, monkeypatch):
    ctx = league(categories=categories)
    trades = [([a], ctx.team_roster(2)[i:i + 2]) for a in ctx.team_roster(1)[:4] for i in (0, 3)]
    ev = TradeEvaluator(ctx)
    chosen = [ev._side(1, give, get, ev.pool)[0] for give, get in trades]
    monkeypatch.setattr("fbb.trades.DROP_CHOICES", 1)  # the lowest season value, whatever the team needs
    plain = [ev._side(1, give, get, ev.pool)[0] for give, get in trades]
    assert DROP_CHOICES > 1 and all(len(s.auto_drops) == 1 for s in chosen)
    assert all(c.delta_ros >= p.delta_ros - 1e-9 for c, p in zip(chosen, plain))
    assert any(c.auto_drops != p.auto_drops for c, p in zip(chosen, plain))


# -- while games are on -------------------------------------------------------------------------------

def _evening(snap, day: int, hours: float) -> None:
    """A night of games that all tipped off ``hours`` ago (still to come, if negative), with every lineup set."""
    snap.current_period = day
    snap.current_matchup_period = next(mp for mp, days in snap.settings.matchup_periods.items() if day in days)
    snap.fetched_at = datetime(2026, 11, 5, 3, tzinfo=timezone.utc)
    snap.schedule.team_tips = {day: {t: snap.fetched_at - timedelta(hours=hours) for t in snap.schedule.games[day]}}
    for team in snap.teams:
        for entry, slot in zip(team.roster, ["G", "F", "C", "UT", "UT", "BE", "BE", "BE"]):
            entry.slot = slot


@pytest.mark.parametrize("categories", [False, True])
@pytest.mark.parametrize("mine, theirs", [("UT", "UT"), ("BE", "BE"), ("BE", "UT"), ("UT", "BE")])
def test_a_trade_during_a_game_leaves_that_game_with_the_team_it_started_for(categories, mine, theirs):
    # A player can't change teams halfway through a game. Credited to whoever has him after the trade, tonight made
    # swapping two identical players worth 20 points to one team or both.
    def tonight(snap, proj):
        _evening(snap, 16, hours=0.5)
        names.append(next(e.player_id for e in snap.team(1).roster
                          if e.slot == mine and snap.players[e.player_id].pro_team in snap.schedule.games[16]))
        names.append(next(e.player_id for e in snap.team(2).roster if e.slot == theirs))
        alike(snap, proj, *names)

    names: list[str] = []
    ctx = league(tonight, categories, seed=5)
    assert ctx.started(names[0]) and ctx.p_play(names[0])[16] > 0
    # In categories a hair is left: tonight and the rest of the week are two players' now, whose luck is their own.
    zero = pytest.approx(0, abs=0.002 if categories else 1e-6)
    for s in TradeEvaluator(ctx).evaluate(1, 2, names[:1], names[1:])["sides"]:
        assert s["delta_ros"] == zero and s["delta_near_per_week"] == zero and s["grade"] == "fair"
        assert s["after_playoff_odds"] == pytest.approx(s["before_playoff_odds"], abs=0.02)


@pytest.mark.parametrize("categories", [False, True])
@pytest.mark.parametrize("day", [16, 21])  # in the middle of a matchup, and its last night
def test_a_trade_with_somebody_playing_waits_for_everyone_in_it(categories, day):
    # One of the two is playing and the other's game is still to come. Moving only the second would give his new team
    # both of tonight's games, and his old one neither: 28 points for swapping a player for his double.
    def tonight(snap, proj):
        _evening(snap, day, hours=0.5)
        names.append(next(e.player_id for e in snap.team(1).roster
                          if e.slot == "UT" and snap.players[e.player_id].pro_team in snap.schedule.games[day]))
        names.append(next(e.player_id for e in snap.team(2).roster if e.slot == "BE"))
        alike(snap, proj, *names)
        team = snap.players[names[0]].pro_team
        for games in snap.schedule.games.values():  # his double's team has the same games, two hours later
            if team in games:
                games.append("LATE")
        snap.players[names[1]].pro_team = proj[names[1]].pro_team = "LATE"
        snap.schedule.team_tips[day]["LATE"] = snap.fetched_at + timedelta(hours=2)

    names: list[str] = []
    ctx = league(tonight, categories, seed=5)
    assert ctx.started(names[0]) and not ctx.started(names[1]) and ctx.p_play(names[1])[day] > 0
    zero = pytest.approx(0, abs=0.002 if categories else 1e-6)
    for s in TradeEvaluator(ctx).evaluate(1, 2, names[:1], names[1:])["sides"]:
        assert s["delta_ros"] == zero and s["delta_this_week"] == zero and s["grade"] == "fair"
        assert s["gives"] == s["outgoing"] and s["receives"] == s["incoming"]


def test_a_trade_waits_for_the_player_a_team_has_to_drop_for_it():
    # Two for one with a full roster. Nobody in the trade has played yet, but the player who has to go for it is playing.
    def tonight(snap, proj):
        _evening(snap, 16, hours=-2)
        entry = snap.team(1).roster[4]
        weak = entry.player_id
        for games in snap.schedule.games.values():
            if snap.players[weak].pro_team in games:
                games.append("LIVE")
        games_tonight = snap.schedule.games[16]
        games_tonight += ["LIVE"] * ("LIVE" not in games_tonight)
        snap.players[weak].pro_team = proj[weak].pro_team = "LIVE"
        snap.schedule.team_tips[16]["LIVE"] = snap.fetched_at - timedelta(hours=0.5)
        proj[weak].fp_pg = 1.0
        names.append(weak)

    names: list[str] = []
    ctx = league(tonight, seed=5)
    ev = TradeEvaluator(ctx)
    get = [p for p in ctx.team_roster(2) if ctx.p_play(p).get(16)][:2]
    give = ctx.team_roster(1)[0]
    r = ev.evaluate(1, 2, [give], get, with_sim=False)
    assert r["sides"][0]["auto_drops"] == names and not any(map(ctx.started, [give, *get]))
    _, rosters = ev._trade_sides([1, 2], {1: {give: 2}, 2: dict.fromkeys(get, 1)}, {1: get, 2: [give]})
    for team, after in rosters.items():
        night = ctx.project_window(after.roster, [16], team_id=team, leaves=after.leaves, joins=after.joins)
        assert night.points == pytest.approx(ctx.project_window(ctx.team_roster(team), [16], team_id=team).points)
    assert all("until tomorrow" in " ".join(step["lines"]) for step in r["math"])


def test_a_trade_that_waits_for_a_drop_still_drops_him():
    # Two for one again. Player 4 has to go for it, and he's playing. By tomorrow the team would miss player 5 a bit less,
    # since his game tonight will be in the books, but then nothing on the page would say what the trade waits for.
    def tonight(snap, proj):
        _evening(snap, 16, hours=0.5)
        for team in snap.schedule.games[16][1::2]:  # half of the games are still to come
            snap.schedule.team_tips[16][team] = snap.fetched_at + timedelta(hours=2)

    ctx = league(tonight, seed=36)
    ev = TradeEvaluator(ctx)
    today, tomorrow = (ev._side(1, ["3"], ["9", "11"], ev.pool, wait)[0].auto_drops for wait in (False, True))
    assert today == ["4"] and tomorrow == ["5"] and ctx.started("4") and not ctx.started("5")
    r = ev.evaluate(1, 2, ["3"], ["9", "11"], with_sim=False)
    assert r["sides"][0]["auto_drops"] == ["4"]
    assert f"{ctx.proj['4'].name} can't be moved until tomorrow" in " ".join(r["math"][0]["lines"])


def test_a_trade_changes_this_week_from_tomorrow_on_once_games_have_started():
    def this_week(hours: float) -> list[float]:
        ctx = league(lambda snap, proj: _evening(snap, 16, hours), seed=5)
        plays = lambda team: [p for p in ctx.team_roster(team) if ctx.s.players[p].pro_team in ctx.s.schedule.games[16]]  # noqa: E731
        give, get = min(plays(1), key=lambda p: ctx.proj[p].fp_pg), max(plays(2), key=lambda p: ctx.proj[p].fp_pg)
        return [s["delta_this_week"] for s in TradeEvaluator(ctx).evaluate(1, 2, [give], [get])["sides"]]

    before, during, over = this_week(-1), this_week(1), this_week(4)
    assert during == pytest.approx(over, abs=1e-6)  # what's left of tonight is the same with the trade as without it
    assert before != pytest.approx(over, abs=0.5)  # it does change a night that hasn't started


@pytest.mark.parametrize("categories", [False, True])
@pytest.mark.parametrize("day", [21, 17])  # the last night of a matchup, and one in the middle of it
@pytest.mark.parametrize("past_his_minutes", [False, True])
def test_the_last_minutes_of_a_night_are_like_any_other(categories, day, past_his_minutes):
    # Games count as on for a while after there's nothing left of them to play. In a category league a team with
    # nobody left to count on the last night broke every page.
    snap = make_snapshot(seed=5)
    if categories:
        snap.settings.scoring = ScoringSettings(kind="categories", categories=NINE_CAT)
    _evening(snap, day, hours=2 if past_his_minutes else 2 + 40 / 60)
    if past_his_minutes:
        for p in snap.players.values():
            usual = p.history[-1]
            if p.pro_team in snap.schedule.games[day]:
                p.recent_games.append(GameLog(season=2027, period=day, team=p.pro_team, minutes=1.3 * usual.minutes / usual.gp,
                                              stats={k: v / usual.gp for k, v in usual.stats.items()}))
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    windows, season = team_windows(ctx), season_windows(ctx)
    if day == 21:
        assert all(w.by_mp[3] == [0.0, 0.0] for w in windows.values())
    assert sum(t.title_odds for t in league_strength(ctx, season)) == pytest.approx(1)
    for team in (1, 2):
        assert team_report(ctx, team, windows, season)["streaming"]["win_prob"] is not None
    result = MatchupSimulator(ctx).simulate(1, 2, 3, n=300)
    assert sum(t["win_prob"] for t in result["teams"]) + result["tie_prob"] == pytest.approx(1)
