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
    with pytest.raises(ValueError, match="roster can hold"):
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


def test_shortlist_uses_spare_budget_after_diversity_pass():
    from fbb.trades import _shortlist

    pre = [(10.0 - i, 3, ("a",), (f"x{i}",)) for i in range(5)]
    pre.append((4.0, 4, ("b",), ("y",)))
    picked = _shortlist(pre, candidates=5, n_shapes=1, n_partners=2)
    assert picked == [(3, ("a",), ("x0",)), (3, ("a",), ("x1",)), (4, ("b",), ("y",)), (3, ("a",), ("x2",)), (3, ("a",), ("x3",))]
    assert len(set(picked)) == 5