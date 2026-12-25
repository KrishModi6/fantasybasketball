"""scripts.backtest_sims, backtest_categories and backtest_rankings: switching settings, the summary of a season still
being played, and what a team really scored (offline)."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

import fbb.context as C
from fbb.boxscore import stat_vector
from fbb.lineup import SlotModel
from fbb.models import LeagueSettings, ScoringSettings
from scripts import backtest_categories as K
from scripts import backtest_rankings as R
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


# -- category leagues (scripts.backtest_categories) ---------------------------------------------------------

def _category_season(weeks: int = 6, players: int = 100) -> dict:
    """A small season as prepare() writes it: four-day weeks, eight NBA teams that play every other day, and box
    scores drawn around what each player is projected for."""
    rng = B.np.random.default_rng(5)
    teams, positions = [f"T{i}" for i in range(8)], ["PG", "SG", "SF", "PF", "C"]
    games = {str(d): teams[:4] if d % 2 else teams[4:] for d in range(1, 4 * weeks + 1)}
    typical = {"FGM": 7, "FGA": 15, "3PM": 2, "3PA": 5, "FTM": 3, "FTA": 4, "OREB": 1.5, "DREB": 4.5, "AST": 4,
               "STL": 1, "BLK": 0.7, "TO": 2, "PF": 2}

    def box(s: dict) -> dict:
        return {**s, "PTS": 2 * s["FGM"] + s["3PM"] + s["FTM"], "REB": s["OREB"] + s["DREB"]}

    fp = ScoringSettings().fantasy_points
    out = {"season": 2026, "weeks": weeks - 2, "dates": {d: str(date(2025, 10, 5) + timedelta(int(d))) for d in games},
           "games": games, "matchup_periods": {str(w): list(range(4 * w - 3, 4 * w + 1)) for w in range(1, weeks + 1)},
           "absences": [], "players": {}, "actual": {}, "box": {}, "proj": {str(w): {} for w in range(1, weeks + 1)}}
    for i in range(players):
        pid, team, level = str(i), teams[i % 8], 1.4 - i / players
        mean = box({k: v * level for k, v in typical.items()})
        played = {}
        for d in (d for d, playing in games.items() if team in playing):
            made = {k: int(rng.binomial(int(rng.poisson(typical[a] * level)), typical[k] / typical[a]))
                    for k, a in (("FGM", "FGA"), ("FTM", "FTA"))}
            real = {k: float(rng.poisson(v * level)) for k, v in typical.items()} | made
            played[d] = box({**real, "FGA": made["FGM"] + real["FGA"], "FTA": made["FTM"] + 1.0})
        out["players"][pid] = {"name": f"P{i}", "positions": [positions[i % 5]]}
        out["actual"][pid] = {d: fp(s) for d, s in played.items()}
        out["box"][pid] = {d: [float(x) for x in stat_vector(s)] for d, s in played.items()}
        for week in out["proj"].values():
            week[pid] = {"team": team, "status": "ACTIVE", "mpg": 34 * level / 1.4, "availability": 0.95,
                         "fp_pg": fp(mean), "fp_sd": 10.0, "per_game": mean, "gp": 30}
    return out


def test_a_category_season_adds_up(monkeypatch):
    for name, value in {"TEAMS": 6, "REG_WEEKS": 4, "CHECKPOINTS": (1, 4), "N_SEASON_SIMS": 400}.items():
        monkeypatch.setattr(B, name, value)
    out, = K.run_league(B.Season(_category_season()), 0)
    weekly, odds = out["weekly"], out["odds"]
    assert len(weekly) == 4 * 15 and sum("sim" in r for r in weekly) == 4 * 3
    for r in weekly:
        margin = sum(2 * y - 1 for y in r["cat_y"])
        assert r["y"] == (1.0 if margin > 0 else 0.0 if margin < 0 else 0.5)
        assert 0 <= r["p"] <= 1 and all(0 <= p <= 1 for p in r["cat_p"]) and abs(r["p"] - r.get("sim", r["p"])) < 0.06
    # Three games a week for four weeks: a win each in one kind of league, nine categories each in the other.
    for kind, a_game in (("most", 1), ("each", 9)):
        for mp in (1, 4):
            rows = [r for r in odds if r["kind"] == kind and r["mp"] == mp]
            assert len(rows) == 6 and sum(r["real_wins"] for r in rows) == sum(r["wins"] for r in rows) == pytest.approx(12 * a_game)
            assert sum(r["made"] for r in rows) == sum(r["playoff"] for r in rows) == pytest.approx(4)
            assert sum(r["won"] for r in rows) == sum(r["title"] for r in rows) == pytest.approx(1)
            assert all(r["made"] for r in rows if r["won"])
    assert [r["mp"] for r in out["ranks"]] == [2] * 6  # ranked once there's a result and while three weeks are left
    K.report([out])


def test_teams_are_ranked_from_the_scores_so_far(monkeypatch):
    for name, value in {"TEAMS": 6, "REG_WEEKS": 5}.items():
        monkeypatch.setattr(B, name, value)
    seen = []
    monkeypatch.setattr(R, "ranked", lambda ctx, records, ranked=R.ranked: seen.append(ctx.s) or ranked(ctx, records))
    out, = R.run_league(B.Season(_category_season(7)), 0)
    assert len(out["weekly"]) == 5 * 15 and [r["mp"] for r in out["ranks"]] == [2] * 6 + [3] * 6
    for snap in seen:  # every week played has its real scores, and no week ahead gives anything away
        for m in snap.matchups:
            assert (m.home_score > 0 and m.away_score > 0) == (m.winner != "UNDECIDED") == (m.matchup_period < snap.current_matchup_period)
            if m.winner != "UNDECIDED":
                assert (m.home_score > m.away_score) == (m.winner == "HOME")
    assert sum(r["record"] for r in out["ranks"][:6]) == 3 and 0 <= R.in_order(out, "next", 3) <= 1
    R.report([out])


def test_the_rankings_are_scored_on_the_weeks_ahead():
    # 1 beats everybody up to week 4 and loses to everybody after. 2 beats 3 throughout.
    def league(last: int) -> dict:
        weekly = [{"mp": mp, "a": a, "b": b, "y": 1.0 if a == 2 or mp <= 4 else 0.0}
                  for mp in range(1, last + 1) for a, b in ((1, 2), (1, 3), (2, 3))]
        return {"weekly": weekly, "ranks": [{"mp": 2, "team": t, "next": soon, "rest": rest}
                                            for t, soon, rest in ((1, 0.9, 0.2), (2, 0.5, 0.8), (3, 0.1, 0.5))]}

    assert R.in_order(league(12), "next", 3) == R.in_order(league(12), "rest", 19) == 1.0
    assert R.in_order(league(12), "next", 19) == R.in_order(league(12), "rest", 3) == pytest.approx(1 / 3)
    assert R.in_order(league(10), "next", 19) == 0.5  # 1 and 3 end level by week 10, so that pair doesn't count


def test_ties_for_the_playoffs_go_by_the_games_between_those_teams_then_points():
    records = {1: (5, 3, 0), 2: (5, 3, 0), 3: (6, 2, 0), 4: (3, 3, 2), 5: (4, 4, 0), 6: (0, 8, 0)}
    points = {1: 10.0, 2: 90.0, 3: 5.0, 4: 40.0, 5: 60.0, 6: 99.0}
    beat = B.np.zeros((7, 7))
    beat[1, 2], beat[4, 5], beat[5, 4] = 2, 1, 1  # 1 won both against 2; 4 and 5 split theirs
    assert K.seeds(records, beat, points) == [3, 1, 2, 5]
    assert K.seeds(records, None, points) == [3, 2, 1, 5]  # every category is a game: only points are left


def test_a_tied_week_counts_as_half():
    s = K.scores([0.7, 0.7], [1.0, 0.5])
    assert s["brier"] == pytest.approx((0.3 ** 2 + 0.2 ** 2) / 2) and s["right"] == 1.0
