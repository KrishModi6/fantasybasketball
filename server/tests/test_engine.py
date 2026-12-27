"""Offline unit tests for the analytics engine."""

from __future__ import annotations

import itertools
import math
import random
from dataclasses import replace
from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pytest

import fbb.context as C
import fbb.projections as P
from fbb.baseline import FALLBACK_LEAGUE_RATES, RATE_STATS, aging_factor, per_game_from_rates, sps_projection
from fbb.connectors.espn import EASTERN, parse_settings
from fbb.constants import season_games
from fbb.connectors.fileimport import normalize_name, parse_upload
from fbb.context import MISS_NEXT_FLOOR, MISS_NEXT_GAME, SEASON_START_GAMES, SEASON_START_MISS_CUT, AnalysisContext
from fbb.enrich import enrich_players
from fbb.improve import add_drop_moves, streaming_moves
from fbb.lineup import SlotModel, solve_day
from fbb.models import GameLog, Player, RosterEntry, ScoringSettings, SeasonLine, TrackingLine
from fbb.projections import MANUAL_LIMIT, ProjectionEngine, games_from_injury_note
from fbb.schedule import GAME_LENGTH
from fbb.strength import MatchupModel, TeamStrength, league_strength, round_robin, season_allplay, team_windows
from fbb.trades import (
    ADVANTAGE_PCT,
    TradeEvaluator,
    TradeSide,
    _PackageValue,
    _PackageValues,
    _balanced_reason,
    _fairness,
    apply_trade,
    find_trades,
    holds_up,
    worst_pct,
)
from fbb.rosters import next_matchup_day, pickup_pool
from fbb.uncertainty import grade, verdict_of
from fbb.valuation import player_values

from factories import make_line, make_snapshot


@pytest.fixture
def no_teammates(monkeypatch):
    """The teammate factor off, for tests of a player's own dips."""
    monkeypatch.setattr(C, "TEAMMATE_BOOST", 0.0)


# ---- scoring -----------------------------------------------------------------


def test_espn_default_points_scoring():
    # 25 pts on 10-20 FG, 2-3 3PT, 3-4 FT, 8 reb, 5 ast, 2 stl, 1 blk, 3 to
    line = {"PTS": 25, "FGM": 10, "FGA": 20, "3PM": 2, "FTM": 3, "FTA": 4, "REB": 8, "AST": 5, "STL": 2, "BLK": 1, "TO": 3}
    expected = 25 + 2 * 10 - 20 + 2 + 3 - 4 + 8 + 2 * 5 + 4 * 2 + 4 * 1 - 2 * 3
    assert ScoringSettings().fantasy_points(line) == expected


def test_derived_misses_are_scored():
    s = ScoringSettings(points={"FGMI": -1})
    assert s.fantasy_points({"FGM": 6, "FGA": 10}) == -4


# ---- baseline ------------------------------------------------------------------


def test_sps_with_no_history_is_league_average():
    b = sps_projection([], 2027, None, {})
    for k in RATE_STATS:
        assert b.rates[k] == pytest.approx(FALLBACK_LEAGUE_RATES[k])
    assert b.weighted_minutes == 0


def test_sps_regresses_small_samples_more():
    big = [make_line(s, 80, 34, 1.6) for s in (2024, 2025, 2026)]
    small = [make_line(2026, 6, 10, 1.6)]
    lg = {}
    b_big = sps_projection(big, 2027, 27, lg)
    b_small = sps_projection(small, 2027, 27, lg)
    lg_ast = FALLBACK_LEAGUE_RATES["AST"]
    # Same underlying talent; the small sample sits much closer to league average.
    assert abs(b_small.rates["AST"] - lg_ast) < abs(b_big.rates["AST"] - lg_ast)


def test_sps_reads_2024_25_onward():
    recent = [make_line(2025, 70, 30, 1.0), make_line(2026, 70, 30, 1.0)]
    older = make_line(2024, 80, 36, 2.0)  # a much better 2023-24, which a 2026-27 projection ignores
    a = sps_projection(recent, 2027, 27, {})
    b = sps_projection([older] + recent, 2027, 27, {})
    assert b.rates == a.rates and b.mpg == a.mpg and b.availability == a.availability
    assert b.seasons_used == [2026, 2025]


def test_enrich_keeps_seasons_from_2024_25():
    lines = [make_line(s, 60, 30, 1.0) for s in (2022, 2023, 2024, 2025, 2026)]
    players = {"x": Player(id="x", name="Not in the dataset", history=lines),
               "3112335": Player(id="3112335", name="Nikola Jokic")}  # filled from the bundled history
    enrich_players(players, 2027)
    assert [h.season for h in players["x"].history] == [2025, 2026]
    assert [h.season for h in players["3112335"].history] == [2025, 2026]


def test_enrich_counts_his_first_season_before_trimming_his_history():
    lines = [make_line(s, 60, 30, 1.0) for s in (2022, 2023, 2024, 2025, 2026)]
    players = {"x": Player(id="x", name="Not in the dataset", history=lines),
               "new": Player(id="new", name="Rookie"),
               "debut": Player(id="debut", name="ESPN says", debut_year=2020)}
    enrich_players(players, 2027)
    assert players["x"].first_season == 2022
    assert players["new"].first_season == 2027
    assert players["debut"].first_season == 2021  # started in calendar 2020: the 2020-21 season


def test_aging_curve_direction():
    assert aging_factor(22, "AST") > 1 > aging_factor(34, "AST")
    assert aging_factor(22, "TO") < 1  # bad stats move the other way
    assert aging_factor(None, "AST") == 1


def test_points_derived_from_makes():
    pg = per_game_from_rates({"FGM": 0.25, "3PM": 0.05, "FTM": 0.1, "FGMI": 0.2, "FTMI": 0.02, "3PMI": 0.1}, 30)
    assert pg["PTS"] == pytest.approx(2 * 7.5 + 1.5 + 3.0)
    assert pg["FGA"] == pytest.approx(7.5 + 6.0)


# ---- lineup optimiser ----------------------------------------------------------


def brute_force(cands, masks, n_slots):
    best = 0.0
    players = list(cands)
    for k in range(min(len(players), n_slots) + 1):
        for subset in itertools.combinations(players, k):
            for perm in itertools.permutations(range(n_slots), k):
                if all(masks[p] >> j & 1 for p, j in zip(subset, perm)):
                    best = max(best, sum(cands[p] for p in subset))
                    break
    return best


def test_lineup_matches_brute_force():
    slots = SlotModel({"PG": 1, "C": 1, "G": 1, "UT": 1, "BE": 3})
    rng = random.Random(1)
    positions = [["PG"], ["SG"], ["C"], ["PG", "SG"], ["SF", "PF"], ["C", "PF"]]
    for _ in range(60):
        n = rng.randint(1, 6)
        cands, masks = {}, {}
        for i in range(n):
            pos = rng.choice(positions)
            cands[i] = round(rng.uniform(5, 60), 1)
            masks[i] = slots.mask_for([], pos)
        got = solve_day([(i, cands[i], masks[i]) for i in cands], slots.n)
        assert len(set(got.values())) == len(got)  # one player per slot
        assert all(masks[p] >> j & 1 for p, j in got.items())  # eligibility respected
        assert sum(cands[p] for p in got) == pytest.approx(brute_force(cands, masks, slots.n))


# ---- injuries & adjustments -----------------------------------------------------


@pytest.mark.parametrize("note,expect", [
    ("He will be re-evaluated in 3-to-4 months.", (47, 52)),  # 105 days * 82/174
    ("Expected to miss 2 weeks with a sprained ankle", (6, 8)),
    ("Suffered a season-ending knee injury", (60, 60)),
    ("Questionable for Friday's game", None),
])
def test_injury_note_parsing(note, expect):
    got = games_from_injury_note(note, 60)
    if expect is None:
        assert got is None
    else:
        assert expect[0] <= got[0] <= expect[1]


# What the note says is still to come, in weeks (None: nothing). The second half is ESPN's own wording from December 2026.
@pytest.mark.parametrize("note,weeks", [
    ("Smith (knee) is expected to miss 4-6 weeks after undergoing surgery Tuesday.", 5),
    ("Smith will be re-evaluated in 2 weeks after an MRI Monday.", 2),
    ("Smith's absence is expected to last 4 weeks.", 4),
    ("Smith will be sidelined over the next 4 weeks.", 4),
    ("Smith was diagnosed with a hamstring strain and sidelined for 2-3 weeks", 2.5),
    ("Smith was ruled out for two weeks", 2),
    ("Smith has been shut down for three weeks", 3),
    ("Smith, who missed the last 3 weeks, will be out another 2 weeks", 2),
    ("Smith has missed the last 3 weeks", None),
    ("Smith has been out for two weeks but could return Friday", None),
    ("Smith is averaging 25 points over the past two weeks", None),
    ("Smith is expected to play Friday, two weeks after spraining his ankle", None),
    ("Smith practiced Monday, two months after surgery", None),
    ("Smith is out after signing a second 10-day contract", None),
    ("Smith is considered day-to-day", None),
    ("Smith avoided a season-ending injury and will miss 3 weeks", 3),
    ("Smith won\u2019t need season-ending surgery", None),
    ("Smith will miss the season opener", None),
    ("Cunningham (knee) will miss at least two more weeks, per Shams Charania of ESPN.", 2),
    ("Johnson will miss at least a few weeks due to a right hamstring strain, Shams Charania of ESPN reports.", 3),
    ("Champagnie (foot) is expected to miss several months, per Josh Robbins of The Athletic.", 120 / 7),
    ("Jackson (foot) is expected to miss 10-to-12 weeks, per Dustin Dopirak of The Indianapolis Star.", 11),
    ("Dort has been diagnosed with an AC joint sprain in his left shoulder and will be re-evaluated in approximately "
     "seven to 10 days.", 8.5 / 7),
    ("Prince underwent arthroscopic right knee surgery Nov. 18 and will be re-evaluated in four weeks", 4),
    ("Wilson (hand) has been dribbling, shooting and doing conditioning work for over a week, though he has yet to be "
     "cleared for contact or practice", None),
    ("Ament will miss his fourth game over the last eight days after returning from a three-game absence.", None),
    ("Doncic (calf) has been ruled out for Thursday's game against the Jazz.", None),
])
def test_an_injury_note_counts_only_time_still_to_come(note, weeks):
    got = games_from_injury_note(note, 200)
    assert (got and got[0]) == (weeks and pytest.approx(weeks * 7 * 82 / 174))


@pytest.mark.parametrize("note", ["Smith is out for the season", "Smith will miss the 2026-27 season",
                                  "Smith won't play again this season", "Smith did not practice and is out for the year",
                                  "Bitadze will miss the remainder of the 2026-27 campaign"])
def test_an_injury_note_can_end_a_season(note):
    assert games_from_injury_note(note, 41)[0] == 41


def test_an_injury_note_counts_from_the_day_it_was_written():
    note = "Smith will miss at least two weeks"
    assert games_from_injury_note(note, 60, days_old=7)[0] == pytest.approx(7 * 82 / 174)
    assert games_from_injury_note(note, 60, days_old=14) is None  # served: ESPN's status says the rest
    snap = make_snapshot(injured={"1": "OUT"})
    p = snap.players["1"]
    p.injury_note = "Smith will miss six weeks"
    p.injury_note_date = snap.schedule.period_dates[snap.current_period] - timedelta(days=21)
    back = ProjectionEngine(snap, model=None).project_all()["1"].chance_back
    assert back[:9] == [0.0] * 9 and back[9] > 0  # three weeks to go: 21 * 82 / 174 is 9.9 games


def test_injury_reduces_games_not_rates():
    snap = make_snapshot(injured={"1": "OUT"})
    proj = ProjectionEngine(snap, model=None).project_all()
    healthy = ProjectionEngine(make_snapshot(), model=None).project_all()
    assert proj["1"].games_lost > 0
    assert proj["1"].fp_pg == pytest.approx(healthy["1"].fp_pg, rel=0.1)
    ctx = AnalysisContext(snap, proj)
    assert ctx.expected_games("1") < AnalysisContext(make_snapshot(), healthy).expected_games("1")


def test_healthy_player_rarely_misses_his_next_game():
    """Availability is a season's worth of misses; the injuries behind his next few mostly haven't happened."""
    snap = make_snapshot()
    snap.current_period = 41  # mid-season: his team has played about 20 games
    ctx = AnalysisContext(snap)
    pr = ctx.proj["1"]
    pp = [v for _, v in sorted(ctx.p_play("1").items())]
    assert pr.availability < 0.99
    miss = 1 - pr.availability
    assert pp[0] == pytest.approx(1 - min(miss, MISS_NEXT_FLOOR + MISS_NEXT_GAME * miss), abs=1e-4)
    assert pp[0] > pp[10] > pp[-1]
    assert pp[-1] == pytest.approx(pr.availability, abs=0.005)


def test_healthy_players_miss_even_less_at_the_seasons_start():
    """Fresh from camp: in his team's first games of the season the ramp's chance of missing is cut, fading."""
    opener = AnalysisContext(make_snapshot())
    pr = opener.proj["1"]
    assert opener.team_games_played(pr.pro_team) == 0
    m = 1 - pr.availability
    near = min(m, MISS_NEXT_FLOOR + MISS_NEXT_GAME * m)
    pp = [v for _, v in sorted(opener.p_play("1").items())]
    for k in (0, 1, 3, 10):
        ramp = m - (m - near) * math.exp(-k / C.MISS_RAMP_GAMES)
        assert pp[k] == pytest.approx(1 - ramp * (1 - SEASON_START_MISS_CUT * math.exp(-k / SEASON_START_GAMES)))
    later = make_snapshot()
    later.current_period = 41
    assert pp[0] > [v for _, v in sorted(AnalysisContext(later, opener.proj).p_play("1").items())][0]


def test_roster_week_swing_grows_in_over_the_season():
    """No roster-wide week swing at the opener; it grows toward TEAM_WEEK_CV with the league's games played."""
    opener = AnalysisContext(make_snapshot())
    assert opener.team_week_cv() == 0.0
    later = make_snapshot()
    later.current_period = 41
    ctx = AnalysisContext(later, opener.proj)
    teams = {t for ts in later.schedule.games.values() for t in ts}
    per_team = sum(len(t) for p, t in later.schedule.games.items() if p < 41) / len(teams)
    assert ctx.team_week_cv() == pytest.approx(C.TEAM_WEEK_CV * (1 - math.exp(-per_team / C.TEAM_WEEK_RAMP_GAMES)))
    assert 0.9 * C.TEAM_WEEK_CV < ctx.team_week_cv() < C.TEAM_WEEK_CV
    roster = [pid for pid in ctx.proj][:10]
    days = opener.matchup_days(1)
    narrow = opener.project_window(roster, days)
    C_ramp, C.TEAM_WEEK_RAMP_GAMES = C.TEAM_WEEK_RAMP_GAMES, 0.0
    try:
        wide = opener.project_window(roster, days)
    finally:
        C.TEAM_WEEK_RAMP_GAMES = C_ramp
    assert narrow.mean == pytest.approx(wide.mean)
    assert narrow.var == pytest.approx(wide.var - (C.TEAM_WEEK_CV * wide.mean) ** 2)


@pytest.mark.usefixtures("no_teammates")
def test_first_games_of_the_season_are_projected_below_his_level():
    """The opening dip: a player's first games fall short of his settled level, fading game by game."""
    f = [P.opening_factor(n) for n in range(1, 60)]
    assert f[0] == pytest.approx((1 - P.OPENING_DIP_MINUTES) * (1 - P.OPENING_DIP_RATE))
    assert all(a < b for a, b in zip(f, f[1:])) and f[-1] == pytest.approx(1.0, abs=1e-3)

    snap = make_snapshot()
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    form = [v for _, v in sorted(ctx.form("1").items())]
    assert form[0] == pytest.approx(f[0]) and form[3] == pytest.approx(f[3])
    days = ctx.matchup_days(1)
    opening = ctx.project_window(["1"], days)
    for pr in ctx.proj.values():
        pr.games_played = 60  # settled in: no dip
    settled = AnalysisContext(snap, ctx.proj)
    assert settled.form("1") == {}
    assert opening.mean < settled.project_window(["1"], days).mean


@pytest.mark.usefixtures("no_teammates")
def test_a_rookie_has_a_deeper_longer_opening_dip():
    f, rookie = [P.opening_factor(n) for n in range(1, 60)], [P.opening_factor(n, True) for n in range(1, 60)]
    assert rookie[0] == pytest.approx(f[0] * (1 - P.ROOKIE_DIP_MINUTES) * (1 - P.ROOKIE_DIP_RATE))
    assert all(r < g for r, g in zip(rookie, f)) and all(a < b for a, b in zip(rookie, rookie[1:]))
    assert rookie[9] < 0.9 < f[3] and rookie[-1] == pytest.approx(1.0, abs=1e-3)

    snap = make_snapshot()
    snap.players["1"].history = []  # no NBA minutes yet
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    assert "rookie" in ctx.proj["1"].flags and "rookie" not in ctx.proj["2"].flags
    form = [v for _, v in sorted(ctx.form("1").items())]
    assert form[0] == pytest.approx(rookie[0]) and form[9] == pytest.approx(rookie[9])


@pytest.mark.usefixtures("no_teammates")
def test_a_second_year_player_in_a_small_role_has_a_deeper_opening_dip():
    f = [P.opening_factors(n) for n in range(1, 60)]
    d = P.SECOND_YEAR_DIP_MINUTES
    second = [P.opening_factors(n, second_year_dip=d) for n in range(1, 60)]
    assert second[0][0] == pytest.approx(f[0][0] * (1 - d)) and second[0][1] == f[0][1]  # minutes only
    assert all(s[0] < g[0] for s, g in zip(second, f)) and second[-1][0] == pytest.approx(1.0, abs=1e-3)

    snap = make_snapshot()
    team = snap.players["1"].pro_team
    snap.players["1"].history = [make_line(2026, 50, 6, 0.8, team)]  # a rookie season deep on the bench
    snap.players["2"].history = [make_line(2026, 75, 36, 1.2, snap.players["2"].pro_team)]  # a rookie starter
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    small, starter = ctx.proj["1"], ctx.proj["2"]
    assert "second_year" in small.flags and small.second_year_dip == pytest.approx(d)
    assert "second_year" in starter.flags and starter.second_year_dip == 0.0  # 28+ minutes: no dip of his own
    assert "second_year" not in ctx.proj["3"].flags and ctx.proj["3"].second_year_dip == 0.0  # three seasons in
    form = [v for _, v in sorted(ctx.form("1").items())]
    assert form[0] == pytest.approx(P.opening_factor(1, second_year_dip=d))
    assert form[3] == pytest.approx(P.opening_factor(4, second_year_dip=d))


@pytest.mark.usefixtures("no_teammates")
def test_rest_of_season_value_counts_his_first_games_at_their_dip():
    snap = make_snapshot()
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    assert ctx.output_games("1") < ctx.expected_games("1")
    values = player_values(ctx)["1"]
    assert values["ros_value"] == pytest.approx(ctx.value_pg["1"] * ctx.output_games("1"))
    for pr in ctx.proj.values():
        pr.games_played = 60
    settled = AnalysisContext(snap, ctx.proj)
    assert settled.output_games("1") == pytest.approx(settled.expected_games("1"))


@pytest.mark.usefixtures("no_teammates")
def test_opening_dip_waits_for_an_injured_player_to_return():
    snap = make_snapshot()
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    ctx.proj["1"].games_out = out = 4
    days = sorted(ctx.team_days[snap.players["1"].pro_team])
    assert min(ctx.form("1")) == days[out]  # his first game back is his first game
    # both dips: his first game of the season, after missing his team's first `out` games
    assert ctx.form("1")[days[out]] == pytest.approx(P.opening_factor(1) * P.return_factor(1, out))


def test_return_dip_is_deeper_and_longer_after_a_longer_absence():
    assert P.return_factor(1, 0) == 1.0
    assert P.return_factor(1, 1) > P.return_factor(1, 4) > P.return_factor(1, 20)
    assert P.return_factor(3, 20) < P.return_factor(3, 2)
    for missed in (1, 4, 20):
        f = [P.return_factor(j, missed) for j in range(1, 60)]
        assert f[0] == pytest.approx(1 - P.RETURN_DIP * math.log1p(missed)) and f[0] < f[1]
        assert all(a <= b for a, b in zip(f, f[1:])) and f[-1] == pytest.approx(1.0, abs=1e-3)


def _season_games(snap, pid: str, played: list[int], minutes: dict[int, float] | None = None) -> list[int]:
    """Give a player games on the listed team games of this season so far (indices into his team's game days)."""
    p = snap.players[pid]
    days = sorted(d for d, teams in snap.schedule.games.items() if p.pro_team in teams and d < snap.current_period)
    games = []
    for i in played:
        m = (minutes or {}).get(i, 30.0)
        games.append(GameLog(season=2027, period=days[i], team=p.pro_team, minutes=m,
                             stats=make_line(2027, 1, m, 1.0, p.pro_team).stats))
    stats: dict[str, float] = {}
    for g in games:
        for k, v in g.stats.items():
            stats[k] = stats.get(k, 0.0) + v
    p.recent_games = games
    p.current = SeasonLine(season=2027, team=p.pro_team, gp=len(games), minutes=sum(g.minutes for g in games),
                           stats=stats)
    return days


@pytest.mark.usefixtures("no_teammates")
def test_return_dip_follows_his_absences():
    """His first games back from an absence are projected below his level, by how many team games he missed."""
    snap = make_snapshot()
    snap.current_period = 41
    days = _season_games(snap, "1", [])
    n = len(days)
    # Played his team's first 5 games, missed the next n - 7, back for the last two.
    _season_games(snap, "1", [0, 1, 2, 3, 4, n - 2, n - 1])
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    pr = ctx.proj["1"]
    assert (pr.games_missed, pr.back_from, pr.games_back) == (0, n - 7, 2)
    first = min(ctx.form("1"))
    assert ctx.form("1")[first] == pytest.approx(P.opening_factor(8) * P.return_factor(3, n - 7))
    # Out for his team's last 3 games and 4 more: his first game back follows all 7.
    snap = make_snapshot()
    snap.current_period = 41
    _season_games(snap, "1", list(range(n - 3)))
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    pr = ctx.proj["1"]
    pr.games_out = out = 4
    assert pr.games_missed == 3
    upcoming = sorted(ctx.team_days[snap.players["1"].pro_team])
    assert ctx.form("1")[upcoming[out]] == pytest.approx(P.opening_factor(n - 2) * P.return_factor(1, 3 + out))


def _pro_teammates(ctx: AnalysisContext) -> tuple[str, str, list[int]]:
    """A pro team's best player, another player of it, and its upcoming days."""
    by_team: dict[str, list[str]] = {}
    for pid, pr in ctx.proj.items():
        by_team.setdefault(ctx.s.players[pid].pro_team, []).append(pid)
    team, pids = max(by_team.items(), key=lambda kv: len(kv[1]))
    star = max(pids, key=lambda pid: ctx.proj[pid].fp_pg)
    mate = next(pid for pid in pids if pid != star)
    return star, mate, sorted(ctx.team_days[team])


def test_teammates_score_more_while_a_star_sits(monkeypatch):
    """A teammate expected to miss games lifts the others' projections on those days, and only those."""
    snap = make_snapshot()
    proj = ProjectionEngine(snap, model=None).project_all()
    ctx = AnalysisContext(snap, proj)
    star, mate, days = _pro_teammates(ctx)
    ctx.proj[star].games_out = 5
    f = ctx.teammates(mate)
    assert all(f[d] > 1.02 for d in days[:5])
    assert all(abs(f.get(d, 1.0) - 1) < 0.02 for d in days[6:])
    with_it = ctx.form(mate)[days[0]]  # it reaches the per-day projection, on top of his own dips
    monkeypatch.setattr(C, "TEAMMATE_BOOST", 0.0)
    without = AnalysisContext(snap, proj).form(mate).get(days[0], 1.0)
    assert with_it == pytest.approx(without * f[days[0]])


def test_teammates_of_a_returning_star_are_projected_lower():
    """A player who has been filling in for a star is projected lower once the star is back."""
    snap = make_snapshot()
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    star, mate, days = _pro_teammates(ctx)
    team = snap.players[mate].pro_team
    snap.players[mate].recent_games = [GameLog(season=2027, period=-k, team=team, minutes=30.0, stats={})
                                       for k in range(1, 11)]
    snap.players[star].recent_games = []  # sat every one of them
    f = ctx.teammates(mate)
    assert all(f[d] < 0.98 for d in days[:5])


def test_teammates_are_neutral_with_nobody_out(monkeypatch):
    """With nobody out and no games to go on, the everyday chance that someone sits leaves projections about
    where they were; with the factor off, they're exactly there."""
    snap = make_snapshot()
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    assert all(abs(v - 1) < 0.02 for pid in ctx.proj for v in ctx.teammates(pid).values())
    monkeypatch.setattr(C, "TEAMMATE_BOOST", 0.0)
    assert all(ctx.teammates(pid) == {} for pid in ctx.proj)


def test_teammate_effect_names_the_star_who_sits():
    """The app's note: his next 7 days go up by about what the per-day factor says, and the star is named."""
    snap = make_snapshot()
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    star, mate, days = _pro_teammates(ctx)
    ctx.proj[star].games_out = 5
    week = ctx.days[:7]
    eff = ctx.teammate_effect(mate, week)
    assert eff is not None and eff["pct"] >= C.TEAMMATE_SHOW_PCT
    assert eff["out"][0][0] == star and eff["back"] == []
    pp, f = ctx.p_play(mate), ctx.teammates(mate)
    mine = [d for d in week if pp.get(d, 0) > 0]
    expected = 100 * (sum(pp[d] * f.get(d, 1.0) for d in mine) / sum(pp[d] for d in mine) - 1)
    assert eff["pct"] == pytest.approx(expected, abs=0.05)
    assert eff["out"][0][1] == pytest.approx(len([d for d in week if d in ctx.team_days[snap.players[star].pro_team]]), abs=0.05)


def test_teammate_effect_names_the_star_who_is_back():
    """A fill-in's note says the star is back, with a drop."""
    snap = make_snapshot()
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    star, mate, days = _pro_teammates(ctx)
    team = snap.players[mate].pro_team
    snap.players[mate].recent_games = [GameLog(season=2027, period=-k, team=team, minutes=30.0, stats={})
                                       for k in range(1, 11)]
    snap.players[star].recent_games = []
    eff = ctx.teammate_effect(mate, ctx.days[:7])
    assert eff is not None and eff["pct"] <= -C.TEAMMATE_SHOW_PCT
    assert star in [t for t, _ in eff["back"]] and eff["out"] == []


def test_teammate_effect_is_quiet_with_nobody_out(monkeypatch):
    """Nothing to explain when nobody is out, and nothing at all with the factor off."""
    snap = make_snapshot()
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    assert all(ctx.teammate_effect(pid, ctx.days[:7]) is None for pid in ctx.proj)
    monkeypatch.setattr(C, "TEAMMATE_BOOST", 0.0)
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    star, mate, _ = _pro_teammates(ctx)
    ctx.proj[star].games_out = 5
    assert ctx.teammate_effect(mate, ctx.days[:7]) is None


def test_update_counts_return_games_minutes_scaled_up(monkeypatch):
    """A short first game back doesn't drag his minutes down for the games after it."""
    snap = make_snapshot()
    snap.current_period = 41
    n = len(_season_games(snap, "1", []))
    _season_games(snap, "1", [*range(10), n - 1], minutes={n - 1: 22.0})
    with_dip = ProjectionEngine(snap, model=None).project_all()["1"].mpg
    monkeypatch.setattr(P, "RETURN_DIP", 0.0)
    without = ProjectionEngine(snap, model=None).project_all()["1"].mpg
    assert with_dip > without


def test_teammates_minutes_come_from_their_own_games():
    """No team-minutes budget: an injured teammate changes nobody else's projected minutes."""
    def team(injured=None):
        snap = make_snapshot(injured=injured)
        for k in "12345678":
            snap.players[k].pro_team = "BOS"
        return ProjectionEngine(snap, model=None).project_all()

    healthy, hurt = team(), team({"1": "OUT"})
    assert all(hurt[k].mpg == pytest.approx(healthy[k].mpg) for k in "2345678")


def test_manual_override_is_bounded():
    from fbb.models import PlayerOverride

    base = ProjectionEngine(make_snapshot(), model=None).project_all()["2"]
    snap = make_snapshot()
    snap.overrides = [PlayerOverride(player_id="2", minutes_pct=0.9, note="huge role")]
    pr = ProjectionEngine(snap, model=None).project_all()["2"]
    assert pr.mpg / base.mpg <= 1 + MANUAL_LIMIT + 1e-9


# ---- in-season update -------------------------------------------------------------

BIG_GAME = {"PTS": 42, "REB": 12, "AST": 9, "STL": 2, "BLK": 1, "TO": 2, "FGM": 15, "FGA": 25, "FTM": 8, "FTA": 9,
            "3PM": 4, "3PA": 9}


def _with_games(seasons: list[int], rookie: bool = False, minutes: float = 36, second_year: bool = False):
    snap = make_snapshot()
    snap.current_period = 40  # every logged game is over
    p = snap.players["1"]
    if rookie:
        p.history = []
    if second_year:
        p.history = [make_line(2026, 50, 6, 0.8, p.pro_team)]  # a rookie season deep on the bench
    p.recent_games = [GameLog(season=s, period=160 + i if s == 2026 else 1 + i, team=p.pro_team, minutes=minutes,
                              stats=BIG_GAME) for i, s in enumerate(seasons)]
    return ProjectionEngine(snap, model=None).project_all()["1"]


def test_todays_game_counts_from_tomorrow():
    """A game in progress (in the log and in the season totals) must not read as a quiet full game."""
    snap = make_snapshot()
    snap.current_period = 5
    base = ProjectionEngine(snap, model=None).project_all()["1"]
    p = snap.players["1"]
    half = {"PTS": 6, "REB": 2, "AST": 1, "FGM": 3, "FGA": 6}
    p.recent_games = [GameLog(season=2027, period=5, team=p.pro_team, minutes=12, stats=half)]
    p.current = SeasonLine(season=2027, team=p.pro_team, gp=1, minutes=12, stats=half)
    pr = ProjectionEngine(snap, model=None).project_all()["1"]
    assert pr.fp_pg == pytest.approx(base.fp_pg)
    assert pr.games_played == 0 and pr.season_fp_pg is None and pr.in_season_weight == 0
    snap.current_period = 6  # the next morning it counts
    assert ProjectionEngine(snap, model=None).project_all()["1"].games_played == 1


def test_only_the_unplayed_part_of_todays_game_is_left():
    snap = make_snapshot()
    p = snap.players["1"]
    today = next(d for d in range(1, 30) if p.pro_team in snap.schedule.games[d])
    snap.current_period = today
    before = AnalysisContext(snap).p_play("1")[today]
    mpg = AnalysisContext(snap).proj["1"].mpg
    p.recent_games = [GameLog(season=2027, period=today, team=p.pro_team, minutes=mpg / 2, stats={"PTS": 8})]
    ctx = AnalysisContext(snap)
    assert ctx.p_play("1")[today] == 1.0  # he's playing
    assert ctx.today_left("1") == pytest.approx(0.5)
    left = ctx.project_window(["1"], [today]).points["1"]
    assert ctx.form("1")[today] <= 0.5  # the share of his game that's left, at his form today
    assert left == pytest.approx(ctx.form("1")[today] * ctx.proj["1"].fp_pg)
    assert before < 1.0  # before tip-off he might sit


def _tip_today(snap, team: str | None = None) -> datetime:
    """Today's tip-off at 7 p.m. Eastern, for ``team`` or every team playing."""
    today = snap.current_period
    tip = datetime.combine(snap.schedule.period_dates[today], time(19), tzinfo=EASTERN)
    snap.schedule.team_tips = {today: {t: tip for t in snap.schedule.games[today] if team in (None, t)}}
    return tip


def test_a_finished_game_today_counts_for_nothing():
    # He sat, or what he scored is already in the matchup totals: either way none of it is still to come.
    snap = make_snapshot()
    p = snap.players["1"]
    snap.current_period = next(d for d in range(1, 30) if p.pro_team in snap.schedule.games[d])
    tip = _tip_today(snap, p.pro_team)
    snap.fetched_at = tip + timedelta(hours=1)
    assert AnalysisContext(snap).p_play("1")[snap.current_period] > 0
    snap.fetched_at = tip + GAME_LENGTH
    assert AnalysisContext(snap).p_play("1")[snap.current_period] == 0
    # Older snapshots have only the day's first and last tip-off: once the last game is over, so is his.
    snap.schedule.team_tips = {}
    snap.schedule.tipoffs = {snap.current_period: (tip - timedelta(hours=1), tip)}
    assert AnalysisContext(snap).p_play("1")[snap.current_period] == 0
    snap.fetched_at = tip + timedelta(hours=1)  # the late game is still on, so his may be too
    assert AnalysisContext(snap).p_play("1")[snap.current_period] > 0


def test_a_free_agent_cant_join_a_game_that_has_tipped_off():
    snap = make_snapshot()
    fa = next(p for p in snap.players.values() if p.fantasy_team_id is None)
    snap.current_period = next(d for d in range(1, 30) if fa.pro_team in snap.schedule.games[d])
    tip = _tip_today(snap)
    snap.fetched_at = tip - timedelta(hours=1)
    assert AnalysisContext(snap).first_day(fa.id) == snap.current_period
    snap.fetched_at = tip + timedelta(minutes=30)
    ctx = AnalysisContext(snap)
    assert ctx.first_day(fa.id) == snap.current_period + 1
    assert ctx.first_day(ctx.team_roster(1)[0]) == snap.current_period  # a rostered player is in already


def test_a_waiver_pickup_plays_once_his_claim_clears():
    snap = make_snapshot()
    snap.current_period = 3  # a Wednesday: week 1 has days 3 to 7 left
    fa = next(p for p in snap.players.values() if p.fantasy_team_id is None)
    _star(snap, fa.id)  # worth streaming
    fa.on_waivers = True
    assert AnalysisContext(snap).first_day(fa.id) == 5  # the league's 48-hour waiver period
    fa.waiver_clears = datetime.combine(snap.schedule.period_dates[6], time(3), tzinfo=EASTERN)
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    assert ctx.first_day(fa.id) == 6
    res = ctx.project_window([fa.id], [3, 4, 5, 6, 7])
    assert res.games[fa.id] == pytest.approx(ctx.expected_games(fa.id, [6, 7]))
    move = next(m for m in streaming_moves(ctx, 1)["moves"] if m["add"] == fa.id)
    assert move["on_waivers"] and move["games_this_week"] == pytest.approx(ctx.expected_games(fa.id, [6, 7]))
    # The player he replaces is dropped when the claim clears, so he plays until then.
    roster, days = ctx.team_roster(1), [3, 4, 5, 6, 7]
    dropped_now = ctx.project_window([p for p in roster if p != move["drop"]] + [fa.id], days, team_id=1).mean
    assert move["delta_this_week"] > dropped_now - ctx.project_window(roster, days, team_id=1).mean


def test_live_window_runs_from_first_tip_until_the_last_game_ends():
    from datetime import datetime, timezone

    from fbb.models import ProSchedule
    from fbb.schedule import GAME_LENGTH, live_window

    first, last = datetime(2026, 10, 23, 23, tzinfo=timezone.utc), datetime(2026, 10, 24, 2, 30, tzinfo=timezone.utc)
    sched = ProSchedule(season=2027, tipoffs={4: (first, last)})
    assert live_window(sched, 4) == (first, last + GAME_LENGTH)
    assert live_window(sched, 5) is None


def test_last_seasons_closing_games_count_before_this_season_starts():
    base = _with_games([])
    pr = _with_games([2026] * 15)
    assert pr.fp_pg > base.fp_pg
    assert pr.carryover_games == 10 and pr.carryover_weight > 0 and pr.in_season_weight == 0
    assert pr.recent_fp_pg == pytest.approx(ScoringSettings().fantasy_points(BIG_GAME))


def test_first_games_minutes_count_scaled_up_by_the_opening_dip(monkeypatch):
    """His first games' minutes count at what they'd be once he settles in; per-minute output as it happened."""
    dipped, late = _with_games([2027] * 3), _with_games([2027] * 40)
    monkeypatch.setattr(P, "OPENING_DIP_MINUTES", 0.0)
    face = _with_games([2027] * 3)
    assert dipped.mpg > face.mpg
    assert dipped.fp_pg / dipped.mpg == pytest.approx(face.fp_pg / face.mpg)
    assert _with_games([2027] * 40).mpg == pytest.approx(late.mpg, rel=0.005)  # long settled in: hardly any


def test_a_rookies_first_minutes_count_scaled_up_by_his_own_dip(monkeypatch):
    dipped = _with_games([2027] * 3, rookie=True)
    assert "rookie" in dipped.flags and "rookie" not in _with_games([2027] * 3).flags
    monkeypatch.setattr(P, "ROOKIE_DIP_MINUTES", 0.0)
    face = _with_games([2027] * 3, rookie=True)
    assert dipped.mpg > face.mpg
    assert dipped.fp_pg / dipped.mpg == pytest.approx(face.fp_pg / face.mpg)


def test_a_second_year_players_first_minutes_count_scaled_up_by_his_dip(monkeypatch):
    dipped = _with_games([2027] * 3, minutes=12, second_year=True)
    assert "second_year" in dipped.flags and dipped.second_year_dip > 0
    monkeypatch.setattr(P, "SECOND_YEAR_DIP_MINUTES", 0.0)
    face = _with_games([2027] * 3, minutes=12, second_year=True)
    assert face.second_year_dip == 0.0 and dipped.mpg > face.mpg
    assert dipped.fp_pg / dipped.mpg == pytest.approx(face.fp_pg / face.mpg)


@pytest.fixture
def preseason_availability(monkeypatch):
    """Availability as projected before the season, without what he has missed since."""
    monkeypatch.setattr(P, "season_availability", lambda preseason, *_: preseason)


def test_a_second_year_players_preseason_projection_stays_his_season_average(monkeypatch, preseason_availability):
    """His preseason minutes are a season average with his dip in it: the level he climbs to is above them, and
    over the games he's projected to play the dip brings him back down to them."""
    pr = _with_games([], second_year=True)
    n_games = round(pr.availability * season_games(2027))
    dips = [P.opening_factors(n, second_year_dip=pr.second_year_dip)[0] / P.opening_factors(n)[0]
            for n in range(1, n_games + 1)]
    monkeypatch.setattr(P, "SECOND_YEAR_DIP_MINUTES", 0.0)
    face = _with_games([], second_year=True)
    assert pr.mpg > face.mpg
    assert pr.mpg * float(np.mean(dips)) == pytest.approx(face.mpg)


def test_a_rookie_already_playing_his_minutes_has_no_minutes_dip_left():
    """The windows keep a rookie's minutes dip only while his minutes so far fall short of his projection."""
    assert _with_games([], rookie=True).rookie_minutes_dip == 1.0  # before his first game: all of it
    assert _with_games([2027] * 3, rookie=True, minutes=4).rookie_minutes_dip == 1.0
    full = _with_games([2027] * 3, rookie=True)  # 36 minutes a game, past any rookie's projection
    assert full.rookie_minutes_dip == 0.0 and _with_games([2027] * 3).rookie_minutes_dip == 0.0
    m, r = P.opening_factors(5, True, full.rookie_minutes_dip)
    assert m == pytest.approx(P.opening_factors(5)[0]) and r < P.opening_factors(5)[1]  # output per minute still dips


def _in_year(years: int | None, monkeypatch=None, **constants):
    """Player 1's projection and context in his ``years``-th NBA season (None: unknown, with seasons behind him)."""
    if monkeypatch:
        for name, value in constants.items():
            monkeypatch.setattr(P, name, value)
    snap = make_snapshot()
    snap.players["1"].first_season = 2027 - years + 1 if years else None
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    return ctx.proj["1"], ctx


def test_the_climb_shrinks_with_each_year_in_the_league():
    climbs = [P.climb_for(y) for y in range(1, 9)]
    assert climbs[0] == P.CLIMB_FIRST_YEAR
    assert all(a > b for a, b in zip(climbs[:6], climbs[1:6]))
    assert climbs[5] > 0 and climbs[6] == climbs[7] == P.climb_for(None) == 0.0


def test_the_climb_counts_only_what_is_still_ahead_of_him():
    c = 0.15
    assert P.climb_factors(5, 1.0, 3, 0.0) == [1.0, 1.0, 1.0]
    start, full = P.CLIMB_START_GAME, P.CLIMB_FULL_GAME
    before = P.climb_factors(0, 1.0, full + 20, c)
    assert before[start - 1] == 1.0  # hasn't started
    assert before[full - 1] == pytest.approx(1 + c)
    assert before[-1] == pytest.approx(1 + c)  # levels off
    mid = (start + full) // 2
    later = P.climb_factors(mid, 1.0, full - mid, c)
    assert later[-1] == pytest.approx(before[-1] / (1 + c * P._climb_read(mid)))


def test_the_updates_read_of_his_climb_trails_the_game_hes_on():
    assert P._climb_read(P.CLIMB_START_GAME) == 0.0
    for seen in (35, 50, P.CLIMB_FULL_GAME):
        assert 0 < P._climb_read(seen) < P._climb_ramp(seen)
    assert P._climb_read(300) == pytest.approx(1.0, abs=0.01)  # long past the top, his recent games are all up there


def test_a_player_expected_to_miss_games_climbs_by_the_games_he_plays():
    c, full = 0.15, P.CLIMB_FULL_GAME
    every_game = P.climb_factors(0, 1.0, full, c)
    half_of_them = P.climb_factors(0, 0.5, 2 * full, c)
    assert half_of_them[2 * full - 1] == pytest.approx(every_game[full - 1])  # the same game of his, twice as far off
    assert half_of_them[full - 1] < every_game[full - 1]

    pr, ctx = _in_year(1)
    normal = ctx.form("1")
    ctx.proj["1"].availability, ctx._form = 0.5, {}
    sits_more = ctx.form("1")
    assert pr.climb > 0 and list(sits_more) == list(normal)
    assert all(a <= b for a, b in zip(sits_more.values(), normal.values()))
    assert sits_more[max(sits_more)] < normal[max(normal)]


def test_a_young_players_preseason_projection_stays_his_season_average(monkeypatch, preseason_availability):
    """The climb moves his season's shape, not its total, however many games he's expected to miss."""
    pr, _ = _in_year(2)
    ramp = P.climb_factors(0, pr.availability, season_games(2027), pr.climb)
    flat, _ = _in_year(2, monkeypatch, CLIMB_FIRST_YEAR=0.0)
    assert pr.climb > 0 and pr.mpg < flat.mpg
    assert pr.mpg * float(np.mean(ramp)) == pytest.approx(flat.mpg)


def test_a_young_players_form_rises_through_the_rest_of_the_season():
    pr, ctx = _in_year(1)
    form = [v for _, v in sorted(ctx.form("1").items())]
    assert len(form) == len(ctx.team_days[ctx.s.players["1"].pro_team])  # every game, not only the opening dip
    assert form[0] < 1 < form[-1]
    assert form[-1] == pytest.approx(P.climb_factors(0, pr.availability, len(form), pr.climb)[-1], rel=0.01)
    _, veteran = _in_year(10)
    assert not veteran.proj["1"].climb
    assert all(v < 1 for v in veteran.form("1").values())  # only his opening dip


def test_a_players_years_set_his_opening_dip_and_veterans_minutes(monkeypatch):
    second = P.SECOND_YEAR_DIP_MINUTES
    assert _in_year(3)[0].second_year_dip <= second * P.EARLY_DIP_BY_YEAR[3]
    assert _in_year(5)[0].second_year_dip == 0.0
    three, four = (P.EARLY_DIP_BY_YEAR[y] for y in (3, 4))
    assert 0 < four < three < 1

    trimmed, unknown, six = _in_year(7)[0], _in_year(None)[0], _in_year(6)[0]
    trim = P.VETERAN_MINUTES
    full, _ = _in_year(7, monkeypatch, VETERAN_MINUTES=1.0)
    assert trim < 1 and trimmed.mpg == pytest.approx(full.mpg * trim)
    assert unknown.mpg == pytest.approx(trimmed.mpg)  # seasons behind him and no first season: established
    assert six.climb > 0 and trimmed.climb == 0.0


def test_the_longest_serving_veterans_minutes_are_trimmed_a_little_more(monkeypatch):
    year = P.LONG_VETERAN_YEARS
    trim, long_trim = P.VETERAN_MINUTES, P.LONG_VETERAN_MINUTES
    long_serving, just_short = _in_year(year)[0], _in_year(year - 1)[0]
    assert long_trim < trim
    assert long_serving.mpg == pytest.approx(just_short.mpg * long_trim / trim)
    full, _ = _in_year(year, monkeypatch, LONG_VETERAN_MINUTES=1.0)
    assert long_serving.mpg == pytest.approx(full.mpg * long_trim)


def test_this_seasons_games_count_more_than_last_seasons():
    base = _with_games([]).fp_pg
    assert _with_games([2027]).fp_pg - base > 2 * (_with_games([2026]).fp_pg - base) > 0


def test_the_preseason_projection_fades_without_a_cutoff():
    """Each game moves the projection a little less than the one before. It used to jump at game 15, when
    everything from before the season was dropped at once, which was worse in all three seasons tested."""
    big_per_min = ScoringSettings().fantasy_points(BIG_GAME) / 36
    prs = [_with_games([2026] * 5 + [2027] * n) for n in range(10, 21)]
    rate, weight = [p.fp_pg / p.mpg for p in prs], [p.in_season_weight for p in prs]
    steps = np.diff(rate)
    assert all(steps > 0) and all(np.diff(steps) < 0)  # no jump
    assert rate[-1] < big_per_min and all(np.diff(weight) > 0) and weight[-1] < 1


def test_a_cutoff_can_still_be_set_for_the_backtest(monkeypatch):
    monkeypatch.setattr(P, "SEASON_ONLY_AFTER_GAMES", 15)
    pr = _with_games([2026] * 5 + [2027] * 15)
    assert pr.fp_pg / pr.mpg == pytest.approx(ScoringSettings().fantasy_points(BIG_GAME) / 36)
    assert pr.in_season_weight == 1 and pr.carryover_games == 0 and pr.carryover_weight == 0


# ---- calendar --------------------------------------------------------------------


def test_matchup_periods_are_monday_to_sunday(snapshot):
    mps = snapshot.settings.matchup_periods
    d = snapshot.schedule.period_dates
    assert d[mps[1][-1]].weekday() == 6
    for mp in range(2, 12):
        assert d[mps[mp][0]].weekday() == 0 and d[mps[mp][-1]].weekday() == 6
    assert max(mps) == 13  # 12 regular weeks + one playoff round


def test_power_score_uses_the_record_only_without_weekly_scores(snapshot):
    base = {ts.team_id: ts for ts in league_strength(AnalysisContext(snapshot), with_sim=False)}
    assert all(ts.power_score == ts.near_allplay and ts.ros_score == ts.projected_allplay and ts.season_weight == 0
               for ts in base.values())
    # Halfway through a 12-week season, records only (a file import): one team is 6-0, everyone else 0-6.
    weakest = min(base.values(), key=lambda ts: ts.projected_allplay).team_id
    for t in snapshot.teams:
        t.wins, t.losses = (6, 0) if t.id == weakest else (0, 6)
    ts = next(t for t in league_strength(AnalysisContext(snapshot), with_sim=False) if t.team_id == weakest)
    assert ts.season_basis == "record" and ts.season_pct == 1.0 and ts.season_weight == pytest.approx(0.25)
    assert ts.power_score == pytest.approx(0.25 * 1.0 + 0.75 * base[weakest].near_allplay)
    assert ts.ros_score == pytest.approx(0.25 * 1.0 + 0.75 * base[weakest].projected_allplay)
    assert "6-0 record counts for 25%" in ts.explanation["summary"]


def _play_weeks(snap, weeks: int, score) -> None:
    """Plays the first ``weeks`` weeks out: ``score(team_id, week)`` is each team's final score."""
    team = {t.id: t for t in snap.teams}
    for m in snap.matchups:
        if m.matchup_period <= weeks:
            m.home_score, m.away_score = score(m.home_team_id, m.matchup_period), score(m.away_team_id, m.matchup_period)
            m.winner = "HOME" if m.home_score > m.away_score else "AWAY"
            won, lost = (m.home_team_id, m.away_team_id) if m.winner == "HOME" else (m.away_team_id, m.home_team_id)
            team[won].wins += 1
            team[lost].losses += 1
    _start_week(snap, weeks + 1)


def test_power_score_ignores_who_a_team_happened_to_play(snapshot):
    # Six weeks in, every team puts up the same score each week: team 1 the most, the last team the least.
    _play_weeks(snapshot, 6, lambda tid, mp: 1500.0 - 50 * tid)
    n = len(snapshot.teams)
    before = {ts.team_id: ts for ts in league_strength(AnalysisContext(snapshot), with_sim=False)}
    for tid, ts in before.items():
        assert ts.season_basis == "all_play" and ts.season_weight == pytest.approx(0.25)  # half of 6/12
        assert ts.season_pct == pytest.approx((n - tid) / (n - 1))
        assert ts.power_score == pytest.approx(0.25 * ts.season_pct + 0.75 * ts.near_allplay)
        assert ts.ros_score == pytest.approx(0.25 * ts.season_pct + 0.75 * ts.projected_allplay)
    # The same scores with the records turned upside down (other opponents): nobody's power score moves.
    for t in snapshot.teams:
        t.wins, t.losses = t.losses, t.wins
    after = {ts.team_id: ts for ts in league_strength(AnalysisContext(snapshot), with_sim=False)}
    assert {tid: ts.power_score for tid, ts in after.items()} == {tid: ts.power_score for tid, ts in before.items()}
    assert "25% of the power score" in after[1].explanation["summary"]


def test_teams_rank_by_the_next_three_weeks_with_the_rest_of_the_season_beside_it(snapshot):
    # Team 1 is the strongest. Its best four players go out for three weeks: it drops now, not for the season.
    healthy = {ts.team_id: ts for ts in league_strength(AnalysisContext(snapshot), with_sim=False)}
    assert healthy[1].rank == healthy[1].ros_rank == 1 and healthy[1].near_weeks == 3
    back = snapshot.schedule.period_dates[snapshot.settings.matchup_periods[4][0]]
    for e in snapshot.team(1).roster[:4]:
        snapshot.players[e.player_id].injury_status, snapshot.players[e.player_id].expected_return = "OUT", back
    ranked = league_strength(AnalysisContext(snapshot), with_sim=False)
    hurt = next(ts for ts in ranked if ts.team_id == 1)
    assert hurt.near_allplay < hurt.projected_allplay - 0.1 and hurt.rank > hurt.ros_rank
    assert [ts.rank for ts in ranked] == list(range(1, len(ranked) + 1))
    assert sorted(ts.ros_rank for ts in ranked) == list(range(1, len(ranked) + 1))
    assert [ts.power_score for ts in ranked] == sorted((ts.power_score for ts in ranked), reverse=True)
    assert "over the next 3 weeks and" in hurt.explanation["summary"]
    # The last regular-season week and the one playoff round are all that's left: two weeks ahead, not three.
    _start_week(snapshot, 12)
    assert all(ts.near_weeks == 2 for ts in league_strength(AnalysisContext(snapshot), with_sim=False))


def test_season_allplay_leaves_out_byes_and_unplayed_weeks():
    snap = make_snapshot(n_teams=5)  # one team sits out every week
    _play_weeks(snap, 2, lambda tid, mp: 1000.0 + tid)
    playing = {mp: sorted(t for m in snap.matchups if m.matchup_period == mp for t in (m.home_team_id, m.away_team_id))
               for mp in (1, 2)}
    assert all(len(ids) == 4 for ids in playing.values())
    rates, weeks = season_allplay(AnalysisContext(snap))
    assert weeks == 2
    for tid, rate in rates.items():
        assert rate == pytest.approx(np.mean([ids.index(tid) / 3 for ids in playing.values() if tid in ids]))
    # Results with no scores behind them (0-0) say nothing about who would have beaten whom.
    for m in snap.matchups:
        m.home_score = m.away_score = 0.0
    assert season_allplay(AnalysisContext(snap)) == ({}, 0)


def test_round_robin_is_balanced():
    rounds = round_robin([1, 2, 3, 4, 5, 6])
    pairs = {frozenset(p) for r in rounds for p in r}
    assert len(rounds) == 5 and len(pairs) == 15


# ---- team strength & trades ------------------------------------------------------


def test_league_strength_probabilities(snapshot):
    ctx = AnalysisContext(snapshot, ProjectionEngine(snapshot, model=None).project_all())
    st = league_strength(ctx)
    assert sum(t.title_odds for t in st) == pytest.approx(1.0, abs=0.01)
    assert sum(t.playoff_odds for t in st) == pytest.approx(2.0, abs=0.02)
    assert st[0].team_id == 1  # the deliberately stronger team
    assert all(0 <= t.power_score <= 1 for t in st)


def _start_week(snap, mp: int) -> None:
    snap.current_matchup_period = mp
    snap.current_period = snap.settings.matchup_periods[mp][0]


def _strength(snap):
    return {ts.team_id: ts for ts in league_strength(AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all()))}


def test_team_luck_is_its_players_luck_at_the_rate_they_start():
    snap = make_snapshot()
    actual = {"PTS": 160.0, "REB": 48.0, "AST": 72.0, "STL": 8.0, "BLK": 8.0, "TO": 16.0, "FGM": 64.0, "FGA": 128.0,
              "FTM": 24.0, "FTA": 32.0, "3PM": 8.0, "3PA": 32.0}
    # Team 1's first player: 32 assists more than his chances were worth over 8 games, 2 points each.
    snap.players["1"].tracking = TrackingLine(season=snap.settings.season, gp=8, minutes=240, actual=actual,
                                              expected={**actual, "AST": 40.0})
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    teams = {ts.team_id: ts for ts in league_strength(ctx, with_sim=False)}
    starts = next(p["starts"] for p in teams[1].explanation["players"] if p["player_id"] == "1")
    weeks = max(1, len(ctx.days)) / 7
    assert starts > 0
    assert teams[1].luck_ppw == pytest.approx(2 * 32 / 8 * starts / weeks)
    assert [p["player_id"] for p in teams[1].explanation["luck"]["players"]] == ["1"]
    assert teams[2].luck_ppw is None  # nobody on team 2 has tracking: no luck to show, not zero


def test_projected_records_add_up_to_each_teams_games():
    # Five teams: one sits out every week, so over 12 weeks some play 9 games and some 10.
    snap = make_snapshot(n_teams=5)
    scheduled = {t.id: 0 for t in snap.teams}
    for m in snap.matchups:
        scheduled[m.home_team_id] += 1
        scheduled[m.away_team_id] += 1
    assert set(scheduled.values()) == {9, 10}
    # Weeks 1 and 2 played: the home team won, except a tie in week 1's first game.
    _start_week(snap, 3)
    team = {t.id: t for t in snap.teams}
    for i, m in enumerate(m for m in snap.matchups if m.matchup_period < 3):
        home, away = team[m.home_team_id], team[m.away_team_id]
        if i == 0:
            m.winner, home.ties, away.ties = "TIE", home.ties + 1, away.ties + 1
        else:
            m.winner, home.wins, away.losses = "HOME", home.wins + 1, away.losses + 1
    for tid, ts in _strength(snap).items():
        assert ts.proj_games == scheduled[tid] and ts.byes == 12 - scheduled[tid]
        assert ts.proj_ties == team[tid].ties
        assert ts.proj_wins + ts.proj_losses + ts.proj_ties == pytest.approx(ts.proj_games)
        w, l, t = ts.proj_record()
        assert w + l + t == ts.proj_games and abs(w - ts.proj_wins) <= 0.5


def test_projected_record_rounds_wins_and_derives_losses():
    ts = TeamStrength(team_id=1, name="A", abbrev="A", owner=None, proj_wins=8.5, proj_losses=8.5, proj_games=17)
    assert ts.proj_record() == (9, 8, 0)  # not 9-9 from rounding both halves up
    ts = TeamStrength(team_id=1, name="A", abbrev="A", owner=None, proj_wins=9.5, proj_losses=5.5, proj_ties=1,
                      proj_games=16)
    assert ts.proj_record() == (10, 5, 1)


def test_playoff_seeds_go_by_win_percentage():
    # Five teams over 12 weeks: two have an extra bye. A 6-2-1 team (.722) is seeded ahead of two 7-3 teams
    # (.700) though it has fewer wins; counting wins gave every extra game away a playoff spot.
    snap = make_snapshot(n_teams=5)
    scheduled = {t.id: 0 for t in snap.teams}
    for m in snap.matchups:
        scheduled[m.home_team_id] += 1
        scheduled[m.away_team_id] += 1
    nine = [tid for tid, n in scheduled.items() if n == 9]
    ten = [tid for tid, n in scheduled.items() if n == 10]
    _start_week(snap, 13)  # the regular season is over
    records = {nine[0]: (6, 2, 1), nine[1]: (2, 6, 1), ten[0]: (7, 3, 0), ten[1]: (7, 3, 0), ten[2]: (1, 9, 0)}
    for t in snap.teams:
        t.wins, t.losses, t.ties = records[t.id]
    st = _strength(snap)
    assert st[nine[0]].playoff_odds == 1.0
    assert st[ten[0]].playoff_odds + st[ten[1]].playoff_odds == pytest.approx(1.0)


def test_a_played_week_without_a_result_still_counts():
    # A demo league (and ESPN until a week's results post): week 1 is over with no result, every record 0-0.
    snap = make_snapshot()
    _start_week(snap, 2)
    assert all(ts.proj_games == 12 and ts.byes == 0 for ts in _strength(snap).values())
    # A file import's records already count week 1, which still has no result: it isn't counted twice.
    team = {t.id: t for t in snap.teams}
    for m in snap.matchups:
        if m.matchup_period == 1:
            team[m.home_team_id].wins += 1
            team[m.away_team_id].losses += 1
    assert all(ts.proj_games == 12 for ts in _strength(snap).values())


def test_a_played_weeks_final_score_decides_it_before_the_result_posts():
    snap = make_snapshot()
    _start_week(snap, 2)
    m = next(m for m in snap.matchups if m.matchup_period == 1)
    m.home_score, m.away_score = 900.0, 1000.0
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    mm = MatchupModel(ctx, team_windows(ctx))
    assert mm.p_win(m.home_team_id, m.away_team_id, 1) < 0.001


def test_two_for_one_drops_and_backfills(snapshot):
    ctx = AnalysisContext(snapshot, ProjectionEngine(snapshot, model=None).project_all())
    a, b = ctx.team_roster(1), ctx.team_roster(2)
    roster, drops, adds = apply_trade(ctx, 1, [a[0]], [b[0], b[1]])
    assert len(drops) == 1 and len(roster) == len(a)
    assert drops[0] not in (b[0], b[1])  # never drops a player just received
    roster_b, drops_b, adds_b = apply_trade(ctx, 2, [b[0], b[1]], [a[0]])
    assert len(adds_b) == 1 and len(roster_b) == len(b)
    assert ctx.s.players[adds_b[0]].fantasy_team_id is None
    assert adds_b == pickup_pool(ctx)[:1]  # the best free agent after the top FA_SKIP, who go fast


def test_an_open_spot_is_filled_before_the_trade():
    snap = make_snapshot(injured={"1": "OUT"})  # team 1's IR slot can take him, so it has a spot to fill
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    ev = TradeEvaluator(ctx)
    a, b = ctx.team_roster(1), ctx.team_roster(2)
    fills = ev.baseline(1).fills
    assert fills == pickup_pool(ctx)[:1]
    # Getting two for one, the extra player takes that spot, so the pickup it would have gone to is part of the cost.
    r = ev.evaluate(1, 2, [a[1]], [b[0], b[1]], with_sim=False)
    me = r["sides"][0]
    assert me["open_spot_adds"] == fills and not me["auto_drops"] and not me["auto_adds"]
    assert fills[0] in me["outgoing"] and set(me["incoming"]) == {b[0], b[1]}
    assert any("open roster spot" in line for line in r["math"][0]["lines"])


def test_a_player_below_a_pickup_counts_as_one(snapshot):
    ctx = AnalysisContext(snapshot, ProjectionEngine(snapshot, model=None).project_all())
    ev = TradeEvaluator(ctx)
    a, b = ctx.team_roster(1), ctx.team_roster(2)
    weak, fa = next((p, f) for f in pickup_pool(ctx) for p in a if ctx.mask[p] & ctx.mask[f] & ~ctx.flex_mask)
    ctx.proj[weak].fp_pg = ctx.value_pg[weak] = 0.5 * ctx.value_pg[fa]  # he now projects below a pickup
    ctx._ros_value.clear()
    ev = TradeEvaluator(ctx)
    start = next_matchup_day(ctx)
    assert ev.baseline(1).leaves == {weak: start}
    r = ev.evaluate(1, 2, [weak], [b[0]], with_sim=False)
    me = r["sides"][0]
    # His spot counts as the pickup from the next matchup on, with or without the trade.
    assert [p for p, _ in me["counted_as_pickups"]] == [weak]
    assert any("his roster spot counts as that pickup" in line for line in r["math"][0]["lines"])
    # The calculation also says what the trade does against the roster exactly as it is.
    as_is = ctx.project_window(a, team_id=1)
    weeks = max(1.0, len(ctx.days) / 7)
    assert me["delta_vs_roster_per_week"] == pytest.approx((me["after_ros"] - as_is.mean) / weeks)
    assert any("Against the roster exactly as it is" in line for line in r["math"][0]["lines"])


def test_an_injured_player_goes_on_ir_and_leaves_his_spot_to_a_pickup():
    # As the season's numbers have it: he holds no active spot there. The team that sends him had that spot either way.
    snap = make_snapshot(injured={"9": "OUT"})  # team 2's first player
    snap.players["9"].injury_note = "Player 9 underwent season-ending surgery."
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    ev = TradeEvaluator(ctx)
    a = sorted(ctx.team_roster(1), key=ctx.ros_value)
    me, them = ev.evaluate(1, 2, [a[0]], ["9"], with_sim=False)["sides"]
    assert len(me["auto_adds"]) == 1 and not me["auto_drops"]
    assert them["open_spot_adds"] and not them["auto_adds"]
    # A star for a player who's done for the season is still a big loss: the pickup is all he brings.
    assert ev.evaluate(1, 2, [a[-1]], ["9"], with_sim=False)["sides"][0]["grade"] == "strong loss"


def test_a_day_to_day_player_in_the_ir_slot_keeps_it():
    # ESPN leaves a player in the IR slot after he's upgraded to day-to-day: his team isn't over the limit,
    # so a trade mustn't drop someone for it (this cost a 2-for-2 50 points a week).
    snap = make_snapshot()
    fa = next(p for p in snap.players.values() if p.fantasy_team_id is None)
    fa.fantasy_team_id, fa.injury_status = 2, "DAY_TO_DAY"
    snap.team(2).roster.append(RosterEntry(player_id=fa.id, slot="IR"))
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    ev = TradeEvaluator(ctx)
    a, b = ctx.team_roster(1), ctx.team_roster(2)
    r = ev.evaluate(1, 2, [a[0], a[1]], [b[0], b[1]], with_sim=False)
    them = r["sides"][1]
    assert not them["auto_drops"] and not them["auto_adds"] and not them["open_spot_adds"]
    # Trading him away takes the spot with him, though: then his old team has to drop a player.
    r = ev.evaluate(1, 2, [a[0]], [fa.id], with_sim=False)
    me, them = r["sides"]
    assert not me["auto_drops"] and them["auto_drops"]
    # And the team that gets him can't put a day-to-day player on IR, so two for one costs it a drop.
    r = ev.evaluate(1, 2, [a[0]], [fa.id, b[0]], with_sim=False)
    assert len(r["sides"][0]["auto_drops"]) == 1


def test_an_injured_player_got_two_for_one_takes_the_empty_ir_slot():
    snap = make_snapshot(injured={"9": "OUT"})  # team 2's first player; team 1's IR slot is empty
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    ev = TradeEvaluator(ctx)
    a, b = ctx.team_roster(1), [p for p in ctx.team_roster(2) if p != "9"]
    r = ev.evaluate(1, 2, [a[0]], ["9", b[0]], with_sim=False)
    me = r["sides"][0]
    assert not me["auto_drops"] and not me["auto_adds"]  # he goes on IR, as he would in ESPN


def _star(snap, pid: str) -> None:
    p = snap.players[pid]
    p.history = [make_line(s, 75, 34, 1.5, p.pro_team) for s in (2024, 2025, 2026)]


def test_an_injured_player_got_two_for_one_costs_a_drop_when_he_returns():
    # He holds the empty IR slot only while he's out: the day he's back team 1 is a player over and drops its
    # weakest. This was a 50-point-a-week phantom in a real league's trade suggestions.
    snap = make_snapshot(injured={"9": "OUT"})
    _star(snap, "9")
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    b = [p for p in ctx.team_roster(2) if p != "9"]
    r = TradeEvaluator(ctx).evaluate(1, 2, [ctx.team_roster(1)[0]], ["9", b[0]], with_sim=False)
    back = min(d for d, v in ctx.p_play("9").items() if v > 0)
    [(dropped, returning, day)] = r["sides"][0]["return_drops"]
    assert returning == "9" and day == snap.schedule.period_dates[back].isoformat()
    assert dropped != "9"  # the star stays, the weakest goes (here the other player team 1 got)
    assert any(f"When Player 9 comes back on {day}" in line for line in r["math"][0]["lines"])


def test_a_returning_ir_player_costs_his_team_its_weakest_player():
    # Team 2 is full with an injured player in its IR slot. Once he's back it's a player over the limit, so its
    # weakest player only plays as long as he isn't; it used to play all nine the rest of the season.
    snap = make_snapshot()
    hurt = next(p for p in snap.players.values() if p.fantasy_team_id is None)
    hurt.fantasy_team_id, hurt.injury_status = 2, "OUT"
    snap.team(2).roster.append(RosterEntry(player_id=hurt.id, slot="IR"))
    _star(snap, hurt.id)
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    roster = ctx.team_roster(2)
    back = min(d for d, v in ctx.p_play(hurt.id).items() if v > 0)
    later = [d for d in ctx.days if d >= back]
    weakest = min((p for p in roster if p != hurt.id),
                  key=lambda p: ctx.value_pg[p] * ctx.expected_games(p, later))
    assert ctx.roster_cuts(2, roster) == {weakest: (back, hurt.id)}
    res = ctx.project_window(roster, team_id=2)
    others = ctx.hurt_later(7)[1]  # the chance one of the seven others is on IR by then
    still_out = dict(zip(ctx.days, 1 - ctx.returned(hurt.id) * (1 - others)))
    assert res.games[weakest] == pytest.approx(sum(ctx.p_play(weakest).get(d, 0) * still_out[d] for d in ctx.days))
    assert res.mean < ctx.project_window(roster).mean
    assert ctx.roster_cuts(1, ctx.team_roster(1)) == {}  # a team within its limit keeps everyone


def test_pickups_never_drop_the_player_in_the_ir_slot():
    # Dropping him frees only the IR slot, which a healthy pickup can't take.
    snap = make_snapshot()
    fa, pickup = [p for p in snap.players.values() if p.fantasy_team_id is None][:2]
    fa.fantasy_team_id, fa.injury_status = 2, "DAY_TO_DAY"
    snap.team(2).roster.append(RosterEntry(player_id=fa.id, slot="IR"))
    _star(snap, pickup.id)  # a free agent worth adding
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    values = player_values(ctx)
    assert fa.id == min(ctx.team_roster(2), key=lambda p: values[p]["ros_value"])  # otherwise the obvious drop
    moves = add_drop_moves(ctx, 2, ctx.project_window(ctx.team_roster(2), team_id=2))
    moves += streaming_moves(ctx, 2)["moves"]
    assert moves and all(m["drop"] != fa.id for m in moves)


def test_a_team_already_over_its_limit_isnt_charged_a_drop_by_a_trade():
    snap = make_snapshot()
    fa = next(p for p in snap.players.values() if p.fantasy_team_id is None)
    fa.fantasy_team_id = 2
    snap.team(2).roster.append(RosterEntry(player_id=fa.id))  # a player more than its slots, on the bench
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    ev = TradeEvaluator(ctx)
    a, b = ctx.team_roster(1), ctx.team_roster(2)
    r = ev.evaluate(1, 2, [a[0]], [b[0]], with_sim=False)
    assert not r["sides"][1]["auto_drops"]


def test_an_even_trade_moves_no_roster_spot_but_the_ir_one():
    # Every 1-for-1 between every two teams, with OUT players about and a day-to-day one in team 2's IR slot:
    # only trading him away for a player who can't take that IR slot costs a drop, and a spot opens only when the
    # player who comes takes an IR slot nobody on the team could use (team 4's).
    snap = make_snapshot(injured={"1": "OUT", "20": "OUT"})
    fa = next(p for p in snap.players.values() if p.fantasy_team_id is None)
    fa.fantasy_team_id, fa.injury_status = 2, "DAY_TO_DAY"
    snap.team(2).roster.append(RosterEntry(player_id=fa.id, slot="IR"))
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    pool = pickup_pool(ctx)
    for t, u in itertools.permutations([t.id for t in snap.teams], 2):
        for p, q in itertools.product(ctx.team_roster(t), ctx.team_roster(u)):
            _, drops, adds = apply_trade(ctx, t, [p], [q], pool)
            spot_leaves = p == fa.id and snap.players[q].injury_status != "OUT"
            spot_opens = t == 4 and snap.players[q].injury_status == "OUT"
            assert (bool(drops), len(adds)) == (spot_leaves, int(spot_opens)), (t, p, q, drops, adds)


def test_trade_evaluation_shape_and_validation(snapshot):
    ctx = AnalysisContext(snapshot, ProjectionEngine(snapshot, model=None).project_all())
    ev = TradeEvaluator(ctx)
    a, b = ctx.team_roster(1), ctx.team_roster(2)
    r = ev.evaluate(1, 2, [a[0]], [b[0]], with_sim=False)
    assert {s["verdict"] for s in r["sides"]} <= {"advantageous", "neutral", "disadvantageous"}
    assert r["math"] and r["players"]
    with pytest.raises(ValueError):
        ev.evaluate(1, 2, [b[0]], [], with_sim=False)  # not on team 1's roster


def _label(pct: float) -> str:
    """The label of a change this size that is sure to happen."""
    return verdict_of(grade(float(pct > 0), abs(pct) >= ADVANTAGE_PCT))


def test_fairness_label_follows_verdicts():
    def label(*pcts):
        sides = [TradeSide(i, f"T{i}", [], [], delta_ros=p * 1000, delta_pct=p, verdict=_label(p)) for i, p in enumerate(pcts)]
        return _fairness(sides)["label"]

    assert label(-0.025, 0.008) == "favors T1"  # one side clearly loses: not "balanced"
    assert label(0.004, -0.003) == "balanced"
    assert label(0.02, 0.001) == "win-win"
    assert label(-0.002, -0.015) == "lose-lose"
    assert label(-0.001, -0.002) == "balanced"  # both lose, but neither past 1%: noise, not "lose-lose"
    assert label(0.003, 0.009) == "balanced"
    assert label(0.0, -0.02) == "favors T0"
    assert label(0.006, 0.003, -0.02) == "favors T0 and T1"


def _one_for_one(pcts=(0.004, -0.003), **extra) -> list[TradeSide]:
    return [TradeSide(1, "T1", ["a"], ["b"], delta_pct=pcts[0], verdict=_label(pcts[0]), **extra),
            TradeSide(2, "T2", ["b"], ["a"], delta_pct=pcts[1], verdict=_label(pcts[1]))]


def _reason_for(a_pg, b_pg, a_games, b_games, sides=None) -> str:
    proj = {"a": SimpleNamespace(name="A Guy", fp_pg=a_pg), "b": SimpleNamespace(name="B Guy", fp_pg=b_pg)}
    values = {"a": {"ros_games": a_games}, "b": {"ros_games": b_games}}
    return _balanced_reason(sides or _one_for_one(), proj, values)


ALSO = "After positions and schedules, neither team gains or loses 1% of its rest-of-season points."


def test_a_balanced_one_for_one_says_how_close_the_players_are():
    assert _reason_for(32.6, 31.2, 76.0, 75.4) == f"A Guy projects 1.4 FP/G more than B Guy, with about the same games left. {ALSO}"
    assert _reason_for(31.2, 32.6, 75.4, 76.0).startswith("B Guy projects 1.4 FP/G more than A Guy,")  # better player first
    assert _reason_for(30.0, 28.0, 60.0, 50.0) == f"A Guy projects 2.0 FP/G more than B Guy, and has 10 more games left. {ALSO}"
    assert _reason_for(30.0, 28.0, 50.0, 60.0) == f"A Guy projects 2.0 FP/G more than B Guy, but has 10 fewer games left. {ALSO}"
    assert _reason_for(30.01, 30.02, 60.0, 60.5).startswith("B Guy and A Guy project the same FP/G, with about the same")
    assert _reason_for(30.0, 30.0, 50.0, 60.0).startswith("A Guy and B Guy project the same FP/G, and B Guy has 10 more games left.")


def test_only_a_balanced_trade_gets_a_reason():
    assert _reason_for(40.0, 20.0, 60.0, 60.0, _one_for_one((0.03, -0.02))) == ""  # favors one team
    assert _reason_for(30.0, 28.0, 60.0, 60.0, _one_for_one((0.02, 0.015))) == ""  # win-win


def test_roster_moves_keep_the_reason_general():
    # A drop or pickup is part of why it came out even, so the two players' gap isn't the explanation.
    general = "After positions, schedules and roster spots, neither team gains or loses 1% of its rest-of-season points."
    assert _reason_for(32.0, 31.0, 60.0, 60.0, _one_for_one(auto_drops=["c"])) == general
    assert _reason_for(32.0, 31.0, 60.0, 60.0, _one_for_one(counted_as_pickups=[["a", "c"]])) == general
    two_for_one = [TradeSide(1, "T1", ["a", "c"], ["b"], verdict="neutral"), TradeSide(2, "T2", ["b"], ["a", "c"], verdict="neutral")]
    assert _reason_for(32.0, 31.0, 60.0, 60.0, two_for_one) == general
    three = [TradeSide(t, f"T{t}", ["a"], ["b"], verdict="neutral") for t in (1, 2, 3)]
    assert _reason_for(32.0, 31.0, 60.0, 60.0, three).endswith("no team gains or loses 1% of its rest-of-season points.")


def test_an_evaluated_trade_explains_itself_only_when_balanced(snapshot):
    ctx = AnalysisContext(snapshot, ProjectionEngine(snapshot, model=None).project_all())
    ev = TradeEvaluator(ctx)
    a, b = ctx.team_roster(1), ctx.team_roster(2)
    seen = set()
    for p, q in itertools.product(a, b):
        r = ev.evaluate(1, 2, [p], [q], with_sim=False)
        label, reason = r["fairness"]["label"], r["fairness"]["reason"]
        seen.add(label == "balanced")
        assert bool(reason) == (label == "balanced"), (p, q, label, reason)
        if not r["sides"][0]["auto_drops"] and not r["sides"][1]["auto_drops"] and reason and "roster spots" not in reason:
            assert ctx.proj[p].name in reason and ctx.proj[q].name in reason
    assert seen == {True, False}  # the fixture has both kinds, so both branches ran


def test_three_team_trade(snapshot):
    ctx = AnalysisContext(snapshot, ProjectionEngine(snapshot, model=None).project_all())
    ev = TradeEvaluator(ctx)
    a, b, c = ctx.team_roster(1), ctx.team_roster(2), ctx.team_roster(3)
    r = ev.evaluate_multi({1: {a[0]: 2}, 2: {b[0]: 3}, 3: {c[0]: 1, c[1]: 2}}, with_sim=False)
    assert r["teams"] == [1, 2, 3] and len(r["sides"]) == 3 and len(r["math"]) == 3
    side = {s["team_id"]: s for s in r["sides"]}
    assert side[1]["receives"] == [c[0]] and side[2]["receives"] == [a[0], c[1]] and side[3]["receives"] == [b[0]]
    assert len(side[3]["auto_adds"]) == 1  # sends two, gets one: picks up a free agent
    assert {"player_id": c[1], "from_team": 3, "to_team": 2} in r["moves"]
    assert r["math"][0]["lines"][0].startswith(f"Sends {ctx.proj[a[0]].name} to {ctx.s.team(2).name}; gets")
    label = r["fairness"]["label"]
    assert label in ("win-win-win", "lose-lose-lose", "balanced") or label.startswith("favors ")
    assert 0 <= r["fairness"]["partner_accept_likelihood"] <= 1
    with pytest.raises(ValueError, match="another team"):
        ev.evaluate_multi({1: {a[0]: 1}, 2: {b[0]: 3}, 3: {c[0]: 1}}, with_sim=False)
    with pytest.raises(ValueError, match="must send or get"):
        ev.evaluate_multi({1: {a[0]: 2}, 2: {b[0]: 1}, 3: {}}, with_sim=False)
    with pytest.raises(ValueError, match="not on the giving roster"):
        ev.evaluate_multi({1: {b[1]: 2}, 2: {b[0]: 3}, 3: {c[0]: 1}}, with_sim=False)


def _position_swap_league():
    """Team 2 carries only centers and team 3 only point guards, so each leaves lineup slots empty that the other
    could fill: a center for a guard of about the same value helps both teams on any set of numbers."""
    snap = make_snapshot()
    for e in snap.team(2).roster:
        snap.players[e.player_id].positions = ["C"]
    for e in snap.team(3).roster:
        snap.players[e.player_id].positions = ["PG"]
    return snap, AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())


def _fair_to_both(r: dict, market: _PackageValues) -> bool:
    give, get = (market.package(tuple(r[k])) for k in ("give", "get"))
    return (r["my_delta_ros"] > 0 and r["my_seen_pct"] >= 0 and r["partner_delta_pct"] >= 0
            and r["partner_seen_pct"] >= 0 and give is not None and get is not None and give.matches(get))


def test_trade_finder_suggests_trades_fair_to_both_teams():
    _, ctx = _position_swap_league()
    ev = TradeEvaluator(ctx)
    rows = find_trades(ctx, 2, ev, candidates=40)
    market = _PackageValues(ev)
    assert rows and all(_fair_to_both(r, market) for r in rows)
    assert any(r["partner_id"] == 3 for r in rows)  # the center-for-guard swaps are found
    weakest = [min(r["my_delta_pct"], r["my_seen_pct"], r["partner_delta_pct"], r["partner_seen_pct"]) for r in rows]
    assert weakest == sorted(weakest, reverse=True)

def test_trade_finder_uses_spare_budget_for_comparable_pairs():
    _, ctx = _position_swap_league()
    ev = TradeEvaluator(ctx)
    seen = []
    original = ev.evaluate
    ev.evaluate = lambda a, b, g, h, **kw: (
        seen.append((tuple(g), tuple(h))) or original(a, b, g, h, **kw)
    )
    find_trades(ctx, 2, ev, partners=[3], candidates=100, limit=100, sizes=frozenset({(1, 1)}))
    assert (("9",), ("20",)) in seen
    assert (("13",), ("23",)) in seen
    assert len(seen) <= 100


def test_a_player_projected_far_above_his_season_isnt_sold_at_his_projection():
    """The bug: ranking by your gain among trades the partner's *projection* barely accepted picked the trades
    the projection and the season numbers disagree on most, so a player projected well above what he's
    averaging (a rookie expected to climb, a 1-game sample) went out at his projection. The other manager sees
    his season average, so a trade like that is one they turn down."""
    _, ctx = _position_swap_league()
    row = next(r for r in find_trades(ctx, 2, candidates=40, sizes=frozenset({(1, 1)})) if r["partner_id"] == 3)
    (out,), (back,), pt = row["give"], row["get"], 3  # a swap both teams gain from

    _, ctx = _position_swap_league()
    pr = ctx.proj[out]
    ctx.proj[out] = replace(pr, games_played=15, season_fp_pg=0.4 * pr.fp_pg)  # averaging 40% of his projection
    ev = TradeEvaluator(ctx)
    assert ev.seen_fp[out] == pytest.approx((15 * 0.4 + 5) / 20 * pr.fp_pg)
    me, them = ev.evaluate(2, pt, [out], [back], with_sim=False)["sides"]
    assert them["seen_delta_pct"] < 0 < them["delta_pct"]  # a gain on the projection, a loss on what they see
    assert not holds_up(me, them, 0.0)
    rows = find_trades(ctx, 2, ev, candidates=40, sizes=frozenset({(1, 1)}))
    assert rows and all(out not in r["give"] for r in rows)


def test_seen_fp_blends_a_small_sample_with_the_projection():
    from fbb.trades import seen_fp_pg

    pr = lambda gp, season, fp: SimpleNamespace(games_played=gp, season_fp_pg=season, fp_pg=fp)  # noqa: E731
    assert seen_fp_pg(pr(1, -2.0, 30.0)) == pytest.approx(24.67, abs=0.01)  # 1 game in, mostly the projection
    assert seen_fp_pg(pr(18, 36.4, 40.9)) == pytest.approx(37.38, abs=0.01)  # 18 games in, mostly the season
    assert seen_fp_pg(pr(0, None, 33.0)) == 33.0  # no games this season: the projection


def test_the_best_player_in_a_deal_has_to_come_back_with_one_nearly_as_good():
    star = _PackageValue(60, 60, 46)
    assert not star.matches(_PackageValue(60, 60, 39))
    assert star.matches(_PackageValue(60, 60, 42))
    # Even with comparable headliners, the whole package must hold up on both estimates.
    assert not star.matches(_PackageValue(40, 60, 42))
    assert not star.matches(_PackageValue(60, 40, 42))


def test_finders_do_not_offer_filler_for_a_healthy_star():
    from fbb.trades import find_asks, find_offers

    snap = make_snapshot()
    lead, filler = (e.player_id for e in snap.team(1).roster[:2])
    target = snap.team(2).roster[0].player_id
    snap.team(1).roster = snap.team(1).roster[:2]
    snap.team(2).roster = snap.team(2).roster[:1]
    projs = ProjectionEngine(snap, model=None).project_all()
    for p in snap.free_agents():
        projs[p.id] = replace(projs[p.id], fp_pg=24, season_fp_pg=24, games_played=60)
    for pid, fp, games_out in ((lead, 46, 24), (filler, 24, 0), (target, 50, 0)):
        projs[pid] = replace(projs[pid], fp_pg=fp, season_fp_pg=fp, games_played=60,
                             games_out=games_out, availability=1.0)
    ctx = AnalysisContext(snap, projs)
    ev = TradeEvaluator(ctx)
    market = _PackageValues(ev)
    assert market.package((lead, filler)) is None
    assert not market.package((lead,)).matches(market.package((target,)))
    assert find_trades(ctx, 1, ev, partners=[2]) == []
    for result in (find_offers(ctx, 1, [target], ev), find_asks(ctx, 2, [target], 1, ev)):
        assert result["offers"] == result["closest"] == []


def test_holds_up_needs_the_partner_to_gain_on_both_sets_of_numbers():
    me = {"delta_pct": 0.01, "seen_delta_pct": 0.0}
    assert holds_up(me, {"delta_pct": 0.001, "seen_delta_pct": 0.002}, 0.0)
    assert not holds_up(me, {"delta_pct": 0.001, "seen_delta_pct": -0.002}, 0.0)  # a loss on what they see
    assert not holds_up(me, {"delta_pct": -0.001, "seen_delta_pct": 0.002}, 0.0)  # a loss on the projection
    assert not holds_up({**me, "seen_delta_pct": -0.002}, {"delta_pct": 0.0, "seen_delta_pct": 0.0}, 0.0)
    assert holds_up({"delta_pct": 0.01, "seen_delta_pct": None}, {"delta_pct": 0.0, "seen_delta_pct": None}, 0.0)
    assert worst_pct(TradeSide(1, "A", [], [], delta_pct=0.02, seen_delta_pct=-0.01)) == -0.01


def test_a_completed_trade_reads_its_season_numbers_the_other_way_round(snapshot):
    from fbb.trades import _reversed_side

    ctx = AnalysisContext(snapshot, ProjectionEngine(snapshot, model=None).project_all())
    s = _reversed_side(TradeSide(1, "A", ["1"], ["9"], delta_pct=0.05, seen_delta_pct=0.1, seen_delta_per_week=4.0,
                                 seen_before_ros=100.0, seen_after_ros=110.0, p_gain=0.8), ctx)
    assert s.gives == ["9"] and s.receives == ["1"] and s.p_gain == pytest.approx(0.2)
    assert s.seen_delta_pct == pytest.approx(-0.1 / 1.1) and s.seen_delta_per_week == -4.0

    # Undone, the trade leaves the team nothing: what it brought is all gain, not 0%.
    s = _reversed_side(TradeSide(1, "A", ["1"], ["9"], delta_pct=-1.0, before_ros=9.0, seen_delta_pct=-1.0,
                                 seen_delta_per_week=-9.0, seen_before_ros=9.0, seen_after_ros=0.0), ctx)
    assert (s.delta_pct, s.seen_delta_pct) == (1.0, 1.0)


def test_an_evaluated_trade_carries_the_season_numbers_and_accepts_on_the_worse(snapshot):
    ctx = AnalysisContext(snapshot, ProjectionEngine(snapshot, model=None).project_all())
    ev = TradeEvaluator(ctx)
    r = ev.evaluate(1, 2, ctx.team_roster(1)[:1], ctx.team_roster(2)[:1], with_sim=False)
    them = r["sides"][1]
    assert all(s["seen_delta_pct"] is not None and s["seen_delta_per_week"] is not None for s in r["sides"])
    worse = min(them["delta_pct"], them["seen_delta_pct"])
    assert r["fairness"]["partner_accept_likelihood"] == pytest.approx(1 / (1 + math.exp(-worse / 0.01)))


def test_trade_finder_exact_package_size(snapshot):
    from collections import Counter

    ctx = AnalysisContext(snapshot, ProjectionEngine(snapshot, model=None).project_all())
    checked: Counter = Counter()
    rows = find_trades(ctx, 2, max_give=2, max_get=2, candidates=40, checked=checked, exact=True)
    assert set(checked) == {"2-for-2"}  # no 1-for-1, 2-for-1 or 1-for-2 is even simulated
    assert all(len(s["give"]) == len(s["get"]) == 2 for s in rows)


# ---- parsers -------------------------------------------------------------------------


def test_parse_espn_settings():
    payload = {"settings": {
        "name": "Hoops", "size": 10,
        "scoringSettings": {"scoringType": "H2H_POINTS", "scoringItems": [
            {"statId": 13, "points": 2}, {"statId": 14, "points": -1}, {"statId": 2, "points": 4}, {"statId": 11, "points": -2}]},
        "rosterSettings": {"lineupSlotCounts": {"0": 1, "4": 1, "11": 3, "12": 3, "13": 1, "14": 0}},
        "scheduleSettings": {"matchupPeriodCount": 19, "playoffTeamCount": 4, "playoffMatchupPeriodLength": 2,
                             "matchupPeriods": {"1": [1, 2, 3]}},
        "acquisitionSettings": {"matchupAcquisitionLimit": 7, "waiverHours": 24},
        "tradeSettings": {"deadlineDate": 1803052800000},
    }}
    s = parse_settings(payload, 2027)
    assert s.scoring.points == {"FGM": 2, "FGA": -1, "STL": 4, "TO": -2}
    assert s.roster_slots == {"PG": 1, "C": 1, "UT": 3, "BE": 3, "IR": 1}
    assert s.playoff_round_weeks == [2, 2] and s.acquisition_limit_per_matchup == 7 and s.waiver_hours == 24
    assert s.trade_deadline is not None and s.trade_deadline.year == 2027


def test_parse_category_league():
    payload = {"settings": {"scoringSettings": {"scoringType": "H2H_CATEGORY", "scoringItems": [
        {"statId": 19}, {"statId": 20}, {"statId": 17}, {"statId": 6}, {"statId": 11, "isReverseItem": True}]}}}
    s = parse_settings(payload, 2027)
    assert s.scoring.kind == "categories" and s.scoring.categories == ["FG%", "FT%", "3PM", "REB", "TO"]
    assert s.waiver_hours == 48  # ESPN's default when the league doesn't say


def test_parse_espn_tipoffs_and_waiver_dates():
    from fbb.connectors.espn import ESPN_PRO_TEAMS, parse_player, parse_pro_schedule

    def ms(dt: datetime) -> int:
        return int(dt.timestamp() * 1000)

    early = datetime(2026, 10, 23, 23, tzinfo=timezone.utc)
    late = early + timedelta(hours=3)
    sched = parse_pro_schedule({"settings": {"proTeams": [
        {"id": 1, "proGamesByScoringPeriod": {"4": [{"date": ms(early)}]}},
        {"id": 2, "proGamesByScoringPeriod": {"4": [{"date": ms(late)}]}}]}}, 2027)
    assert sched.team_tips[4] == {ESPN_PRO_TEAMS[1]: early, ESPN_PRO_TEAMS[2]: late}
    assert sched.tipoffs[4] == (early, late)
    clears = datetime(2026, 10, 25, 7, tzinfo=timezone.utc)  # 3 a.m. Eastern
    p = parse_player({"player": {"id": 5}, "status": "WAIVERS", "waiverProcessDate": ms(clears)}, 2027)
    assert p.on_waivers and p.waiver_clears == clears and p.waiver_clears.date().day == 25
    assert parse_player({"player": {"id": 6}, "status": "FREEAGENT"}, 2027).waiver_clears is None


def test_csv_import_and_name_matching():
    spec = parse_upload("league.csv", b"team,owner,player\nA,Al,Luka Doncic\nA,Al,Jaren Jackson Jr.\nB,Bo,Nikola Jokic\n")
    assert [t["name"] for t in spec["teams"]] == ["A", "B"]
    assert normalize_name("Luka Dončić") == normalize_name("luka doncic")
    assert normalize_name("Jaren Jackson Jr.") == "jaren jackson"


def test_category_league_end_to_end():
    snap = make_snapshot()
    snap.settings.scoring = ScoringSettings(kind="categories", categories=["FG%", "FT%", "3PM", "REB", "AST", "STL", "BLK", "TO", "PTS"])
    ctx = AnalysisContext(snap, ProjectionEngine(snap, model=None).project_all())
    st = league_strength(ctx)
    assert sum(t.title_odds for t in st) == pytest.approx(1.0, abs=0.01)
    assert st[0].explanation["category_win_prob"]
    g = ctx.cat_valuer.gscores("1")
    assert set(g) == set(snap.settings.scoring.categories)


def test_espn_teams_keep_owner_ids():
    from fbb.connectors.espn import parse_teams

    data = {"members": [{"id": "{A-1}", "displayName": "Pat"}],
            "teams": [{"id": 4, "name": "Hoopers", "owners": ["{A-1}"]}, {"id": 5, "name": "Bricks"}]}
    hoopers, bricks = parse_teams(data)
    assert (hoopers.owner_name, hoopers.owner_ids) == ("Pat", ["{A-1}"])
    assert bricks.owner_ids == []


def test_trade_shortlist_is_not_one_deal_with_every_throw_in():
    from fbb.trades import TOP_SHARE, _shortlist

    # One deal plus every possible throw-in scores highest; real alternatives (2-for-2s, other partners) score lower.
    pre = [(100 - i, 2, ("star", f"filler{i}"), ("their_star",)) for i in range(60)]
    pre += [(30 - i, 3 + i % 4, (f"a{i}", f"b{i}"), (f"c{i}", f"d{i}")) for i in range(40)]
    pre.sort(key=lambda x: -x[0])
    short = _shortlist(pre, 40, 4, n_partners=6)
    copies = [s for s in short if s[2] == ("their_star",)]
    assert len(short) == len(set(short)) == 40
    assert len(copies) <= int(40 * TOP_SHARE) + 2  # the reserved top scores, then at most 2 per exact package
    assert sum(len(give) == 2 == len(get) for _, give, get in short) >= 20
    assert short[0] == (2, ("star", "filler0"), ("their_star",))  # the best quick score is always simulated


def _calendar(season: dict):
    import datetime as dt

    from fbb.models import ProSchedule

    start = dt.date.fromisoformat(season["period_1"])
    counts = season["team_games"]
    return ProSchedule(season=start.year + 1,
                       period_dates={p: start + dt.timedelta(days=p - 1) for p in range(1, len(counts) + 1)},
                       games={p: ["T"] * n for p, n in enumerate(counts, 1) if n})


def test_espn_matchups_match_real_seasons():
    """ESPN lists matchup periods as weeks; rebuilding their days must reproduce ESPN's own dates."""
    import json
    from pathlib import Path

    from fbb.schedule import espn_matchup_periods

    seasons = json.loads((Path(__file__).parent / "data" / "espn_calendars.json").read_text())
    for name, season in seasons.items():
        if name.startswith("_"):
            continue
        weeks = {int(k): v for k, v in season["espn_weeks"].items()}
        days = espn_matchup_periods(_calendar(season), weeks, season.get("final_period"))
        assert days is not None, f"{name}: a different number of weeks than ESPN's calendar"
        assert len(days) == len(weeks)
        for mp, (first, last) in season["espn_days"].items():
            played = [p for p in days[int(mp)] if season["team_games"][p - 1]]
            assert (played[0], played[-1]) == (first, last), f"{name} matchup {mp}"


def test_espn_matchups_2026_27_calendar():
    import datetime as dt
    import json
    from pathlib import Path

    from fbb.schedule import build_matchup_periods, espn_matchup_periods

    season = json.loads((Path(__file__).parent / "data" / "espn_calendars.json").read_text())["2026-27"]
    sched = _calendar(season)
    weeks = {int(k): v for k, v in season["espn_weeks"].items()}
    days = espn_matchup_periods(sched, weeks, season["final_period"])
    span = lambda mp: (sched.period_dates[days[mp][0]], sched.period_dates[days[mp][-1]])  # noqa: E731
    # ESPN's own dates (a league's schedule page, 2026-11-28).
    assert span(1) == (dt.date(2026, 10, 20), dt.date(2026, 10, 25))  # opening night to the first Sunday
    assert span(7) == (dt.date(2026, 11, 30), dt.date(2026, 12, 6))  # NBA Cup knockout weeks stay apart
    assert span(8) == (dt.date(2026, 12, 7), dt.date(2026, 12, 13))
    assert span(17) == (dt.date(2027, 2, 8), dt.date(2027, 2, 14))
    assert span(18) == (dt.date(2027, 2, 15), dt.date(2027, 2, 28))  # All-Star break, merged
    assert span(19) == (dt.date(2027, 3, 1), dt.date(2027, 3, 7))
    assert span(20) == (dt.date(2027, 3, 8), dt.date(2027, 3, 21))  # two-week playoff rounds
    assert span(21) == (dt.date(2027, 3, 22), dt.date(2027, 4, 4))  # ESPN ends a week before the NBA
    # Without ESPN's last scoring day the NBA's last week is one too many, so the default calendar steps in,
    # and it comes out the same.
    assert espn_matchup_periods(sched, weeks) is None
    assert build_matchup_periods(sched, 19, [2, 2]) == days


def test_espn_matchups_fall_back_when_weeks_disagree():
    import json
    from pathlib import Path

    from fbb.schedule import build_matchup_periods, espn_matchup_periods

    season = json.loads((Path(__file__).parent / "data" / "espn_calendars.json").read_text())["2026-27"]
    sched = _calendar(season)
    assert espn_matchup_periods(sched, {1: [1], 2: [2, 30]}) is None  # ESPN counting 30 weeks: not this season
    default = build_matchup_periods(sched, 19, [2, 2])
    assert len(default) == 21 and default[1][0] == 1


def test_trade_finder_searches_only_the_sizes_asked_for():
    from collections import Counter

    from fbb.trades import EVEN_SIZES

    _, ctx = _position_swap_league()  # one with fair trades in every size, so the rows below aren't empty
    checked: Counter = Counter()
    rows = find_trades(ctx, 2, candidates=40, sizes=EVEN_SIZES, checked=checked)
    assert checked and set(checked) <= {"1-for-1", "2-for-2"}  # no 2-for-1 or 1-for-2 is even simulated
    assert all(len(r["give"]) == len(r["get"]) for r in rows)
    checked.clear()
    find_trades(ctx, 2, candidates=40, sizes=frozenset({(2, 1)}), checked=checked)
    assert set(checked) == {"2-for-1"}
    checked.clear()
    rows = find_trades(ctx, 2, candidates=40, sizes=frozenset({(3, 3)}), checked=checked)
    assert set(checked) == {"3-for-3"}
    assert rows and all(len(r["give"]) == len(r["get"]) == 3 for r in rows)


def test_offer_finder_prices_the_players_you_pick():
    from collections import Counter

    from fbb.trades import find_offers

    _, ctx = _position_swap_league()
    ev = TradeEvaluator(ctx)
    target = ctx.team_roster(3)[0]
    checked: Counter = Counter()
    r = find_offers(ctx, 2, [target], ev, checked=checked)
    assert r["partner_id"] == 3 and r["get"] == [target]
    assert set(checked) <= {"1-for-1", "2-for-1", "3-for-1"}
    assert r["offers"]
    gains = [o["my_delta_ros"] for o in r["offers"]]
    assert gains == sorted(gains, reverse=True)  # best for you first
    mine = set(ctx.team_roster(2))
    assert all(set(o["give"]) <= mine and o["my_delta_pct"] > 0 and o["my_seen_pct"] >= 0
               and min(o["partner_delta_pct"], o["partner_seen_pct"]) >= 0
               for o in r["offers"])
    assert not r["closest"]

    checked.clear()
    one = find_offers(ctx, 2, [target], ev, frozenset({1}), checked=checked)
    assert set(checked) == {"1-for-1"} and all(len(o["give"]) == 1 for o in one["offers"])
    two = find_offers(ctx, 2, ctx.team_roster(3)[:2], ev, frozenset({2}))
    assert all(len(o["give"]) == 2 for o in two["offers"] + two["closest"])


def test_ask_finder_prices_what_you_shop():
    from collections import Counter

    from fbb.trades import find_asks

    _, ctx = _position_swap_league()
    ev = TradeEvaluator(ctx)
    shop = ctx.team_roster(2)[0]
    checked: Counter = Counter()
    r = find_asks(ctx, 2, [shop], 3, ev, checked=checked)
    assert r["partner_id"] == 3 and r["give"] == [shop]
    assert set(checked) <= {"1-for-1", "1-for-2", "1-for-3"}
    assert r["offers"]
    gains = [o["my_delta_ros"] for o in r["offers"]]
    assert gains == sorted(gains, reverse=True)  # the most you can ask for first
    theirs = set(ctx.team_roster(3))
    assert all(o["give"] == [shop] and set(o["get"]) <= theirs and o["partner_delta_pct"] >= 0
               and o["partner_seen_pct"] >= 0 and o["my_delta_pct"] > 0 and o["my_seen_pct"] >= 0
               for o in r["offers"])
    assert not r["closest"]

    one = find_asks(ctx, 2, [shop], 3, ev, frozenset({1}))
    assert all(len(o["get"]) == 1 for o in one["offers"] + one["closest"])
    every = find_asks(ctx, 2, [shop], None, ev)
    assert every["partner_id"] is None
    assert all(o["partner_id"] != 2 for o in every["offers"])
    assert max(Counter(o["partner_id"] for o in every["offers"]).values(), default=0) <= 3  # spread across teams


@pytest.mark.parametrize(("my_pct", "my_seen", "partner_pct", "close", "blocked"), [
    (0.005, 0.005, -0.002, True, False),
    (0.005, 0.005, -0.02, False, False),
    (-0.002, 0.005, -0.002, False, False),
    (-0.002, 0.005, 0.005, False, True),
    (0.005, -0.002, 0.005, False, True),
    (0.005, -0.002, -0.002, False, False),
])
def test_target_search_protects_the_requester_on_both_estimates(
        monkeypatch, my_pct, my_seen, partner_pct, close, blocked):
    from fbb.trades import find_offers

    _, ctx = _position_swap_league()
    ev = TradeEvaluator(ctx)
    evaluate = ev.evaluate

    def with_lineup_impact(*args, **kwargs):
        result = evaluate(*args, **kwargs)
        mine, partner = result["sides"]
        mine["delta_pct"] = my_pct
        mine["seen_delta_pct"] = my_seen
        partner["seen_delta_pct"] = partner_pct  # the partner gains on projections in this fixture
        return result

    monkeypatch.setattr(ev, "evaluate", with_lineup_impact)
    target = ctx.team_roster(3)[0]
    result = find_offers(ctx, 2, [target], ev, frozenset({1}))
    assert result["offers"] == []
    assert bool(result["closest"]) is close
    assert bool(result["requester_blocked"]) is blocked


def test_ask_finder_rejects_bad_picks(snapshot):
    from fbb.trades import find_asks

    ctx = AnalysisContext(snapshot, ProjectionEngine(snapshot, model=None).project_all())
    ev = TradeEvaluator(ctx)
    cases = {
        "at least one": ([], 2),
        "up to 3": (ctx.team_roster(1)[:4], 2),
        "isn't on": ([ctx.team_roster(2)[0]], 2),
        "isn't in this league": (["no-such-player"], 2),
        "another team": ([ctx.team_roster(1)[0]], 1),
    }
    for msg, (players, partner) in cases.items():
        with pytest.raises(ValueError, match=msg):
            find_asks(ctx, 1, players, partner, ev)


def test_three_team_finder_rotates_one_player_each(snapshot):
    from collections import Counter

    from fbb.trades import find_three_team_trades

    ctx = AnalysisContext(snapshot, ProjectionEngine(snapshot, model=None).project_all())
    ev = TradeEvaluator(ctx)
    checked: Counter = Counter()
    rows = find_three_team_trades(ctx, 1, ev, candidates=40, checked=checked)
    assert 0 < checked["3-team"] <= 40
    assert all(r["my_delta_ros"] > 0 for r in rows)
    weakest = [min(r["my_delta_pct"], r["my_seen_pct"], *(min(p["delta_pct"], p["seen_pct"]) for p in r["partners"]))
               for r in rows]
    assert weakest == sorted(weakest, reverse=True)
    for r in rows:
        me, p, q = r["teams"]
        assert me == 1 and len({me, p, q}) == 3
        moves = {(m["from_team"], m["to_team"]) for m in r["moves"]}
        assert moves == {(1, p), (p, q), (q, 1)}  # you -> P -> Q -> you
        assert r["give"] == [next(m["player_id"] for m in r["moves"] if m["from_team"] == 1)]
        assert r["get"] == [next(m["player_id"] for m in r["moves"] if m["to_team"] == 1)]
        assert [s["team_id"] for s in r["partners"]] == [p, q]
        assert all(s["delta_pct"] >= 0 and s["seen_pct"] >= 0 for s in r["partners"]) and r["my_seen_pct"] >= 0
    assert max(Counter(frozenset(r["teams"][1:]) for r in rows).values(), default=0) <= 2

    with_3 = find_three_team_trades(ctx, 1, ev, partners=[3], candidates=20)
    assert all(3 in r["teams"] for r in with_3)
    with_3_4 = find_three_team_trades(ctx, 1, ev, partners=[3, 4], candidates=20)
    assert all(set(r["teams"]) == {1, 3, 4} for r in with_3_4)


def test_offer_finder_rejects_bad_picks(snapshot):
    from fbb.trades import find_offers

    ctx = AnalysisContext(snapshot, ProjectionEngine(snapshot, model=None).project_all())
    ev = TradeEvaluator(ctx)
    fa = snapshot.free_agents()[0].id
    cases = {
        "at least one": [],
        "up to 3": ctx.team_roster(2)[:4],
        "already on": [ctx.team_roster(1)[0]],
        "free agent": [fa],
        "one team": [ctx.team_roster(2)[0], ctx.team_roster(3)[0]],
        "isn't in this league": ["no-such-player"],
    }
    for msg, targets in cases.items():
        with pytest.raises(ValueError, match=msg):
            find_offers(ctx, 1, targets, ev)
