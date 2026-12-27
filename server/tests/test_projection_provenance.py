from factories import make_snapshot
from fbb.projections import ProjectionEngine, ProjectionModel


def test_prior_only_source_is_labeled(monkeypatch):
    monkeypatch.setattr(ProjectionModel, "load", lambda: None)
    snap = make_snapshot(n_teams=2, roster=2)
    no_history = snap.players["1"]
    with_history = snap.players["2"]
    no_history.history = []
    sources = ProjectionEngine(snap)._preseason([no_history, with_history])
    assert sources["1"]["sources"][0].source == "League-rate prior (no recent player history)"
    assert sources["2"]["sources"][0].source == "Stat baseline (SPS)"

def test_future_league_rates_cannot_change_preseason_baseline():
    from fbb.baseline import FALLBACK_LEAGUE_RATES, sps_projection

    past = dict(FALLBACK_LEAGUE_RATES)
    future = {**past, "REB": past["REB"] * 10}
    past_only = sps_projection([], 2023, None, {2020: past})
    with_future = sps_projection([], 2023, None, {2020: past, 2023: future})
    assert with_future.rates == past_only.rates


def test_historical_projection_requires_dated_prior_rates():
    import pytest
    from fbb.baseline import FALLBACK_LEAGUE_RATES, sps_projection

    with pytest.raises(ValueError, match="prior league rates"):
        sps_projection([], 2025, None, {2025: FALLBACK_LEAGUE_RATES})
    assert sps_projection([], 2026, None, {}).rates == FALLBACK_LEAGUE_RATES