import pytest

from factories import make_snapshot
from fbb.context import AnalysisContext
from fbb.projections import ProjectionEngine
from fbb.trades import apply_trade

def test_trade_rejects_incoming_package_larger_than_roster():
    snap = make_snapshot(n_teams=2, roster=2)
    snap.settings.roster_slots = {"UT": 1}
    snap.teams[0].roster = snap.teams[0].roster[:1]
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    with pytest.raises(ValueError, match="received players"):
        apply_trade(ctx, 1, ctx.team_roster(1), ctx.team_roster(2), pool=[])

def test_multi_trade_allocates_each_pickup_once():
    from fbb.trades import TradeEvaluator
    snap = make_snapshot(n_teams=3, roster=4)
    snap.settings.roster_slots = {"UT": 4}
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    a, b, c = [ctx.team_roster(i) for i in (1, 2, 3)]
    result = TradeEvaluator(ctx).evaluate_multi({1: {a[0]: 3, a[1]: 3}, 2: {b[0]: 3, b[1]: 3}, 3: {c[0]: 1, c[1]: 2}}, with_sim=False)
    adds = [p for side in result["sides"] for p in side["auto_adds"]]
    assert len(adds) == 2
    assert len(adds) == len(set(adds))

def test_roster_cut_ignores_nba_games_after_fantasy_horizon(monkeypatch):
    snap = make_snapshot(n_teams=2, roster=2)
    snap.settings.roster_slots = {"UT": 1}
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    day = ctx.s.current_period
    ctx.days = [day]
    ctx.value_pg["1"] = ctx.value_pg["2"] = 1.0
    monkeypatch.setattr(ctx, "p_play", lambda pid: {day: 0.1 if pid == "1" else 1.0, day + 100: 100.0 if pid == "1" else 0.0})
    cuts = ctx.roster_cuts(1, ["1", "2"])
    assert "1" in cuts and "2" not in cuts

def test_baseline_allocates_each_pickup_once():
    from fbb.trades import TradeEvaluator
    snap = make_snapshot(n_teams=3, roster=3)
    snap.settings.roster_slots = {"UT": 4}
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    evaluator = TradeEvaluator(ctx)
    fills = [p for t in snap.teams for p in evaluator.baseline(t.id)[1]]
    assert len(fills) == 3
    assert len(fills) == len(set(fills))

def test_efg_variance_handles_weighted_made_threes():
    from types import SimpleNamespace
    from fbb.strength import MatchupModel
    ctx = SimpleNamespace(scoring=SimpleNamespace(categories=["EFG%"]), s=SimpleNamespace(current_matchup_period=1, matchups=[]), is_points=False)
    one = SimpleNamespace(stats_by_mp={1: {"FGA": 10.0, "FGM": 10.0, "3PM": 4.0}}, stat_var_by_mp={1: {}})
    two = SimpleNamespace(stats_by_mp={1: {"FGA": 10.0, "FGM": 10.0, "3PM": 3.6}}, stat_var_by_mp={1: {}})
    prob = MatchupModel(ctx, {1: one, 2: two}).cat_probs(1, 2, 1)["EFG%"]
    assert 0.5 < prob < 0.9

def test_joint_allocations_remain_unique_and_repeatable():
    from fbb.trades import TradeEvaluator
    snap = make_snapshot(n_teams=4, roster=3)
    snap.settings.roster_slots = {"UT": 4}
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    evaluator = TradeEvaluator(ctx)
    evaluator.replacement = float("inf")
    a, b, c = [ctx.team_roster(i) for i in (1, 2, 3)]
    sends = {1: {a[0]: 3, a[1]: 3}, 2: {b[0]: 3, b[1]: 3}, 3: {c[0]: 1, c[1]: 2}}
    result = evaluator.evaluate_multi(sends, with_sim=False)
    repeat = evaluator.evaluate_multi(dict(reversed(list(sends.items()))), with_sim=False)
    sides = {s["team_id"]: s for s in result["sides"]}
    assert {t: (s["auto_adds"], s["auto_drops"], s["counted_as_pickups"]) for t, s in sides.items()} == {s["team_id"]: (s["auto_adds"], s["auto_drops"], s["counted_as_pickups"]) for s in repeat["sides"]}
    before = {t.id: list(evaluator.baseline(t.id)[0]) for t in snap.teams}
    after = {t.id: list(evaluator.baseline(t.id)[0]) for t in snap.teams}
    for team_id, side in sides.items():
        before[team_id] = [p for p in before[team_id] if p not in {old for old, _ in side["counted_as_pickups"]}] + [new for _, new in side["counted_as_pickups"]]
        after[team_id] = [p for p in ctx.team_roster(team_id) if p not in side["gives"] and p not in side["auto_drops"]] + side["receives"] + side["auto_adds"]
    assert any(s["counted_as_pickups"] for s in sides.values())
    for rosters in (before, after):
        players = [p for roster in rosters.values() for p in roster]
        assert len(players) == len(set(players))