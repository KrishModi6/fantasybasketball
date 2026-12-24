"""scripts.backtest_sims: switching settings, and the summary of a season still being played (offline)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import fbb.context as C
from fbb.lineup import SlotModel
from fbb.models import LeagueSettings
from scripts import backtest_sims as B


def test_app_config_is_the_app_as_shipped():
    shipped = C.MISS_NEXT_GAME
    try:
        B.apply_config(B.CONFIGS["base"])
        assert C.MISS_NEXT_GAME == 1.0  # the flat miss rate the study started from
    finally:
        B.apply_config(B.CONFIGS["app"])
    assert C.MISS_NEXT_GAME == shipped
    assert "app" not in B.STUDY and B.GROUPS[B.APP_GROUP] == ["app"]


def _row(mp: int, a: int, p: float, real_a: float, real_b: float) -> dict:
    row = {"cfg": "app", "mp": mp, "a": a, "b": a + 1, "p_mc": p, "p_norm": p, "real_a": real_a, "real_b": real_b,
           "m_p10": -40.0, "m_p90": 40.0}
    for side, real in (("a", real_a), ("b", real_b)):
        row.update({f"mean_{side}": 500.0, f"sd_{side}": 40.0, f"q_{side}": [450, 475, 500, 525, 550],
                    f"pit_{side}": 0.5, f"norm_mean_{side}": 500.0, f"norm_sd_{side}": 40.0,
                    f"starts_{side}": 38.0, f"real_starts_{side}": 38.0})
        row[f"real_{side}"] = real
    return row


def test_summary_of_a_season_in_progress_goes_week_by_week():
    # Week 1: both favourites win and every score lands in its 80% range. Week 2: the favourite loses one,
    # and one score (600) is above its range.
    weekly = [_row(1, 1, 0.7, 520, 480), _row(1, 3, 0.4, 490, 510),
              _row(2, 1, 0.8, 470, 530), _row(2, 3, 0.6, 600, 500)]
    s = B.summarize([{"season": 2027, "league": 0, "weekly": weekly, "odds": [], "outcome": None}])
    by_week = s["weekly"]["app"]["by_week"]
    assert by_week[1] == {"matchups": 2, "brier": pytest.approx((0.3 ** 2 + 0.4 ** 2) / 2), "favourites_won": 1.0,
                          "range80": 1.0}
    assert by_week[2]["favourites_won"] == 0.5
    assert by_week[2]["range80"] == 0.75
    assert s["season"] == {}  # no playoff odds to check until the season is over


def test_summary_from_streamed_columns_matches_whole_leagues():
    """The daily report feeds leagues to WeeklyRows one at a time and keeps only their small fields;
    the numbers must be the ones summarize() gives when handed the whole leagues."""
    import json

    def league(n: int, shift: float) -> dict:
        weekly = [dict(_row(mp, a, 0.3 + 0.1 * a + shift, 480 + 20 * a + shift, 500 - mp), cfg=cfg)
                  for cfg in ("base", "app") for mp in (1, 2) for a in (1, 3)]
        return {"season": 2027, "league": n, "weekly": weekly, "odds": [], "outcome": None}

    leagues = [league(n, n / 10) for n in range(4)] + [league(2, 0.05)]  # league 2 again: the later one counts
    weekly = B.WeeklyRows()
    for lg in leagues:
        weekly.add(lg)
    small = [{k: lg[k] for k in ("season", "league", "odds", "outcome")} for lg in leagues]
    streamed = B.summarize(small, weekly)
    assert json.dumps(streamed) == json.dumps(B.summarize(leagues))
    assert streamed["leagues"] == 4 and streamed["weekly"]["app"]["matchups"] == 16
    assert list(streamed["weekly"]) == ["base", "app"]


def _inputs(**row) -> dict:
    """One player's inputs for week 1, as prepare() writes them. ``row``: what it says about his injury."""
    days = [str(d) for d in range(1, 15)]
    return {
        "season": 2026, "first": 1, "weeks": 1, "matchup_periods": {"1": list(range(1, 8)), "2": list(range(8, 15))},
        "dates": {d: f"2025-10-{int(d) + 5:02d}" for d in days}, "games": {d: ["AAA", "BBB"] for d in days},
        "absences": [[0.0, 0.25, 0.5, 0.75] + [1.0] * 78, [0.4, 0.6] + [0.9] * 80],
        "players": {"p": {"name": "P", "positions": ["C"]}}, "actual": {"p": {}},
        "proj": {"1": {"p": {"team": "AAA", "status": "OUT", "mpg": 30.0, "availability": 0.9, "fp_pg": 30.0, "fp_sd": 9.0,
                             "per_game": {"PTS": 20.0}, **row}}},
    }


def test_the_backtest_brings_injured_players_back_as_the_app_does():
    pr = B.Season(_inputs(away=0)).proj[1]["p"]
    assert pr.chance_back == [0.0, 0.25, 0.5, 0.75] + [1.0] * 10  # his team's games left, 14 of them
    assert pr.games_out == 2 and pr.games_lost == pytest.approx(2.5)
    assert B.Season(_inputs(away=1)).proj[1]["p"].games_out == 1
    assert B.Season(_inputs(away=None)).proj[1]["p"].games_lost == 0


def test_inputs_from_before_gradual_returns_still_load():
    old = _inputs(games_out=4.0)
    del old["absences"]
    pr = B.Season(old).proj[1]["p"]
    assert not pr.chance_back and pr.games_out == pr.games_lost == 4


def test_the_chance_of_being_back_counts_the_absences_that_ended():
    assert B.back_by(B.np.array([0, 1, 1, 3]), 5) == [0.25, 0.75, 0.75, 1.0, 1.0]


# -- the real score ---------------------------------------------------------------------------------------

def _real(actual: dict[str, dict[int, float]], on_ir: set[str] = frozenset(), days=(1, 2)) -> tuple[float, int]:
    """Real scores of centers, who can only fill C and the three UT slots. Each is worth his number a game."""
    settings = LeagueSettings(name="T", season=2026)
    slots = SlotModel(settings.roster_slots)
    season = SimpleNamespace(actual=actual, settings=settings, slots=slots, mask={p: slots.mask_for([], ["C"]) for p in actual})
    return B.real_score(season, list(actual), on_ir, list(days), {p: float(p) for p in actual})


def test_a_real_lineup_is_the_best_of_whoever_plays_without_hindsight():
    # Five centers play on day 1 for four slots: the least valuable sits, though his was the best game of the night.
    everyone = {str(v): {1: 10.0} for v in (50, 40, 30, 20)} | {"10": {1: 99.0, 2: 7.0}}
    assert _real(everyone) == (47.0, 5)
    # With one of the four out that night, he starts.
    assert _real({**everyone, "50": {}}) == (136.0, 5)


def test_a_player_back_from_ir_takes_the_place_of_the_least_valuable():
    # 13 players and one on IR, who is back on day 2. Only the least valuable of the 14 has a game on day 3.
    team = {str(v): {} for v in range(20, 32)} | {"5": {1: 8.0, 3: 8.0}, "60": {2: 40.0}}
    assert _real(team, {"60"}, days=(1, 2, 3)) == (48.0, 2)
    assert _real({**team, "60": {}}, {"60"}, days=(1, 2, 3)) == (16.0, 2)
