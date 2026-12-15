"""Team strength: weekly score distributions, matchup odds, season simulation.

Points leagues: a team's weekly score is approximately Normal with the mean and
variance accumulated from every expected start in ``AnalysisContext.project_window``
(sum of many independent player-games -> CLT), so
    P(A beats B) = Phi((mu_A - mu_B) / sqrt(var_A + var_B)).

Category leagues: each category total is approximated as Normal (percentages
via the delta method), giving per-category win probabilities; the matchup
result is the Poisson-binomial count of categories won (ties split).

The headline "power score" is an all-play win rate (each team vs. every other
team, every week), which removes schedule luck: mostly the expected one over the
next three weeks, partly the real one over the weeks played. Beside it is the same
score over the rest of the regular season. Playoff and title odds come from a Monte Carlo of the actual remaining schedule
and the bracket.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from itertools import combinations

import numpy as np

from .constants import LOWER_IS_BETTER, RATIO_STATS
from .context import AnalysisContext, WindowResult


def normal_cdf(z: float) -> float:
    """Standard normal CDF. erfc keeps precision in the tails."""
    return 0.5 * math.erfc(-z / math.sqrt(2.0))


N_SIMS = 5000
WINNERS_BRACKET = "WINNERS_BRACKET"  # ESPN's playoffTierType for a championship-bracket game
# Points leagues: how far a team's projected level can be off for the whole rest of the season (injuries,
# trades and form that the weekly spread treats as independent). Each simulated season draws one level
# per team. Without it playoff odds were far too sure (calibration slope 0.49); at 0.10 the slope is 0.93
# and the Brier score 9% lower (scripts/backtest_sims.py). Draft-day odds are still a little too sure.
SEASON_TEAM_CV = 0.10
# Both power scores count the weeks played for this much of the share of the regular season they make up (so by
# the last week they're half of it) and the projection for the rest. Until 7.2.1 it was the head-to-head record
# at the full share, over the rest of the season. In 900 synthetic leagues on 2023-24 to 2025-26 box scores, the
# pairs of teams put in the right order for the next three weeks: that 64.5%, all-play at half the share over the
# rest of the season 66.8%, and over the next three weeks 68.8% (docs/METHODOLOGY.md, section 3).
SEASON_WEIGHT = 0.5
NEAR_WEEKS = 3  # the power score that ranks teams looks this many weeks ahead, the current one included


@dataclass
class TeamStrength:
    team_id: int
    name: str
    abbrev: str
    owner: str | None
    rank: int = 0  # by power_score: how good the team is right now
    power_score: float = 0.0  # season_weight * season_pct + (1 - season_weight) * near_allplay
    near_allplay: float = 0.0  # expected all-play win rate over the next NEAR_WEEKS weeks
    near_weeks: int = NEAR_WEEKS  # how many weeks that is (fewer at the end of the season)
    ros_rank: int = 0  # by ros_score
    ros_score: float = 0.0  # the same blend with projected_allplay: the rest of the season
    projected_allplay: float = 0.0  # expected all-play win rate over the remaining regular-season weeks
    season_pct: float | None = None  # win rate in the weeks played, ties as half (None before any)
    season_basis: str | None = None  # what season_pct is: "all_play", or "record" without weekly scores
    season_weight: float = 0.0  # how much of both scores season_pct is
    ppw: float = 0.0
    ppw_vs_avg: float = 0.0
    luck_ppw: float | None = None  # pts/week its players ran above (+) or below (-) their xFP; None without tracking
    wins: int = 0
    losses: int = 0
    ties: int = 0
    proj_wins: float = 0.0  # expected final wins
    proj_losses: float = 0.0  # proj_wins + proj_losses + proj_ties == proj_games
    proj_ties: int = 0  # ties so far (the simulation plays the rest to a result)
    proj_games: int = 0  # regular-season games: fewer than the weeks when the team has byes
    byes: int = 0  # regular-season weeks without a game (an odd number of teams leaves one out each week)
    playoff_odds: float = 0.0
    title_odds: float = 0.0
    avg_seed: float = 0.0
    current: dict | None = None
    explanation: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)

    def proj_record(self) -> tuple[int, int, int]:
        """The projected record in whole games: expected wins rounded, the rest losses (and the ties so far),
        so it adds up to the team's games. Rounding wins and losses each on their own could make it a game
        more."""
        w = math.floor(self.proj_wins + 0.5)
        return w, self.proj_games - self.proj_ties - w, self.proj_ties


class MatchupModel:
    """Win probabilities from per-team, per-matchup-period window results."""

    def __init__(self, ctx: AnalysisContext, results: dict[int, WindowResult]):
        self.ctx = ctx
        self.results = results
        # Points already scored in an undecided week: this week's so far, or the final score of a week that's
        # over but has no result in the league yet (which then decides it).
        self.partial: dict[tuple[int, int], float] = {}
        cur = ctx.s.current_matchup_period
        if ctx.is_points:
            for m in ctx.s.matchups:
                if m.matchup_period <= cur and m.winner == "UNDECIDED":
                    self.partial[(m.home_team_id, m.matchup_period)] = m.home_score
                    if m.away_team_id is not None:
                        self.partial[(m.away_team_id, m.matchup_period)] = m.away_score

    def parts(self, team_id: int, mp: int) -> tuple[float, float, float]:
        """A week's score in two parts, and its variance: the points still to come (projected) and the points
        already scored (fixed). Only the first can still turn out differently."""
        m, v = self.results[team_id].by_mp.get(mp, [0.0, 0.0])
        return m, self.partial.get((team_id, mp), 0.0), v

    def dist(self, team_id: int, mp: int) -> tuple[float, float]:
        m, scored, v = self.parts(team_id, mp)
        return m + scored, v

    def cat_probs(self, a: int, b: int, mp: int) -> dict[str, float]:
        cats = self.ctx.scoring.categories
        sa = self.results[a].stats_by_mp.get(mp, {})
        sb = self.results[b].stats_by_mp.get(mp, {})
        va = self.results[a].stat_var_by_mp.get(mp, {})
        vb = self.results[b].stat_var_by_mp.get(mp, {})
        out = {}
        for c in cats:
            if c in RATIO_STATS:
                num, den = RATIO_STATS[c]
                ma, aa = _made(sa, num), sa.get(den, 0.0)
                mb, ab = _made(sb, num), sb.get(den, 0.0)
                if aa <= 0 or ab <= 0:
                    out[c] = 0.5
                    continue
                pa, pb = ma / aa, mb / ab
                # Delta method: Var(M/A) ~ Var(M)/A^2 + p^2 Var(A)/A^2 - 2p Cov/A^2 (binomial makes given attempts)
                var_a = (aa * pa * (1 - pa) + 0.15 * va.get(den, aa) * pa * pa) / aa ** 2
                var_b = (ab * pb * (1 - pb) + 0.15 * vb.get(den, ab) * pb * pb) / ab ** 2
                z = (pa - pb) / math.sqrt(max(var_a + var_b, 1e-9))
            else:
                key = c
                z = (sa.get(key, 0.0) - sb.get(key, 0.0)) / math.sqrt(max(va.get(key, 0.0) + vb.get(key, 0.0), 1e-6))
                if c in LOWER_IS_BETTER:
                    z = -z
            out[c] = normal_cdf(z)
        return out

    def p_win(self, a: int, b: int, mp: int) -> float:
        if self.ctx.is_points:
            ma, va = self.dist(a, mp)
            mb, vb = self.dist(b, mp)
            return normal_cdf((ma - mb) / math.sqrt(max(va + vb, 1.0)))
        probs = list(self.cat_probs(a, b, mp).values())
        dist = np.zeros(len(probs) + 1)
        dist[0] = 1.0
        for p in probs:  # Poisson-binomial DP
            dist[1:] = dist[1:] * (1 - p) + dist[:-1] * p
            dist[0] *= 1 - p
        n = len(probs)
        wins = dist[np.arange(n + 1) > n / 2].sum()
        ties = dist[n // 2] if n % 2 == 0 else 0.0
        return float(wins + 0.5 * ties)


def _made(stats: dict[str, float], num: str) -> float:
    if num == "EFGM":
        return stats.get("FGM", 0.0) + 0.5 * stats.get("3PM", 0.0)
    return stats.get(num, 0.0)


def team_windows(ctx: AnalysisContext, rosters: dict[int, list[str]] | None = None) -> dict[int, WindowResult]:
    out = {}
    for t in ctx.s.teams:
        roster = rosters[t.id] if rosters and t.id in rosters else ctx.team_roster(t.id)
        out[t.id] = ctx.project_window(roster, team_id=t.id)
    return out


def remaining_schedule(ctx: AnalysisContext) -> list[tuple[int, int, int]]:
    """(mp, home, away) for the regular-season matchups not in the teams' records; round-robin if unknown.

    That's every undecided matchup from the current week on, and a week that's over with no result yet
    (ESPN between a week's end and its results; a demo league, which never has any). A file import's
    records can already count those weeks, so a past one is added only while both teams' records and
    games left fall short of their schedule.
    """
    reg = ctx.s.settings.regular_season_matchups
    cur = ctx.s.current_matchup_period
    scheduled = [m for m in ctx.s.matchups if m.away_team_id is not None and m.matchup_period <= reg]
    if scheduled:
        games = [(m.matchup_period, m.home_team_id, m.away_team_id) for m in scheduled
                 if m.matchup_period >= cur and m.winner == "UNDECIDED"]
        short = {t.id: -(t.wins + t.losses + t.ties) for t in ctx.s.teams}
        for m in scheduled:
            short[m.home_team_id] = short.get(m.home_team_id, 0) + 1
            short[m.away_team_id] = short.get(m.away_team_id, 0) + 1
        for _, a, b in games:
            short[a] -= 1
            short[b] -= 1
        past = [m for m in scheduled if m.matchup_period < cur and m.winner == "UNDECIDED"]
        for m in sorted(past, key=lambda m: -m.matchup_period):  # the latest week is the one still to post
            if short[m.home_team_id] > 0 and short[m.away_team_id] > 0:
                games.append((m.matchup_period, m.home_team_id, m.away_team_id))
                short[m.home_team_id] -= 1
                short[m.away_team_id] -= 1
        return games
    ids = [t.id for t in ctx.s.teams]
    rr = round_robin(ids)
    out = []
    for mp in range(cur, reg + 1):
        for a, b in rr[(mp - 1) % len(rr)]:
            out.append((mp, a, b))
    return out


def round_robin(ids: list[int]) -> list[list[tuple[int, int]]]:
    teams = list(ids)
    if len(teams) % 2:
        teams.append(-1)
    n = len(teams)
    rounds = []
    for r in range(n - 1):
        pairs = []
        for i in range(n // 2):
            a, b = teams[i], teams[n - 1 - i]
            if a != -1 and b != -1:
                pairs.append((a, b) if r % 2 == 0 else (b, a))
        rounds.append(pairs)
        teams = [teams[0]] + [teams[-1]] + teams[1:-1]
    return rounds


def simulate_season(ctx: AnalysisContext, mm: MatchupModel, n: int = N_SIMS, seed: int = 11,
                    ppw: dict[int, float] | None = None) -> dict[int, dict]:
    rng = np.random.default_rng(seed)
    ids = [t.id for t in ctx.s.teams]
    col = {tid: i for i, tid in enumerate(ids)}
    T = len(ids)
    won = np.zeros((n, T))  # wins in the games simulated
    left = {tid: 0 for tid in ids}
    pcache: dict[tuple, float] = {}
    level = 1 + SEASON_TEAM_CV * rng.standard_normal((n, T)) if SEASON_TEAM_CV > 0 and ctx.is_points else None
    for mp, a, b in remaining_schedule(ctx):
        if level is not None:
            a_wins = _margin(mm, a, b, mp, level[:, col[a]], level[:, col[b]], rng) > 0
        else:
            key = (a, b, mp)
            if key not in pcache:
                pcache[key] = mm.p_win(a, b, mp)
            a_wins = rng.random(n) < pcache[key]
        won[:, col[a]] += a_wins
        won[:, col[b]] += ~a_wins
        left[a] += 1
        left[b] += 1
    wins = won + np.array([t.wins + 0.5 * t.ties for t in ctx.s.teams])  # standings: a tie is half a win
    # Standings go by win percentage: with an odd number of teams some play a game fewer (a bye), and
    # counting wins gave each extra game about 8 points of playoff odds. With equal games it's the same order.
    games = np.array([t.wins + t.losses + t.ties + left[t.id] for t in ctx.s.teams], dtype=float)
    pct = wins / np.maximum(games, 1.0)

    # Seeding: win percentage, then a tiebreak that favours stronger teams (proxy for H2H/points). The tiebreak
    # stays below the smallest gap between two different percentages, so it only orders exact ties.
    strength = np.array([ppw.get(tid, 0.0) if ppw else 0.0 for tid in ids])
    tiebreak = strength / (strength.std() + 1e-9) * 0.01 + rng.random((n, T)) * 0.02
    order = np.argsort(-(pct + tiebreak * 1e-3), axis=1)
    k = min(ctx.s.settings.playoff_teams, T)
    playoff_mps = sorted(mp for mp in ctx.s.settings.matchup_periods if mp > ctx.s.settings.regular_season_matchups)
    # Once the league has its playoff bracket, the playoffs are played from where they stand: the teams still
    # in it, the games as paired, and the results so far. Before that, the bracket is seeded from each
    # simulated season's standings.
    live = league_bracket(ctx, col, playoff_mps)
    if live is None:
        seeds = order[:, :k]  # (n, k) team columns by seed
        champion = _simulate_bracket(seeds, ids, mm, playoff_mps, rng, level)
    else:
        seeds = np.tile(np.array(live.field), (n, 1))  # the real field, best record first
        champion = _play_bracket(np.tile(np.array(live.slots), (n, 1)), ids, mm, playoff_mps[live.round:], rng,
                                 level, live.decided)

    out = {}
    reg = ctx.s.settings.regular_season_matchups
    for t in ctx.s.teams:
        c = col[t.id]
        made = (seeds == c).any(axis=1)
        seed_pos = np.where(seeds == c, np.arange(1, seeds.shape[1] + 1), 0).sum(axis=1)
        games = t.wins + t.losses + t.ties + left[t.id]
        exp_wins = t.wins + float(won[:, c].mean())
        out[t.id] = {
            "proj_wins": exp_wins,
            "proj_losses": games - t.ties - exp_wins,
            "proj_ties": t.ties,
            "proj_games": games,
            "byes": max(0, reg - games),
            "playoff_odds": float(made.mean()),
            "title_odds": float((champion == c).mean()),
            "avg_seed": float(seed_pos[made].mean()) if made.any() else 0.0,
        }
    return out


@dataclass
class LiveBracket:
    """The championship bracket as the league has it (team columns, as in simulate_season)."""
    field: list[int]  # every team that made the playoffs, best record first
    round: int  # index of the round being played (0 = the first)
    slots: list[int]  # that round's pairings, two slots a game; -1 is a bye
    decided: dict[tuple[int, frozenset], int]  # (matchup period, the two teams) -> winner, for games with a result


def league_bracket(ctx: AnalysisContext, col: dict[int, int], playoff_mps: list[int]) -> LiveBracket | None:
    """The playoffs as they stand, from the bracket games the league lists (ESPN marks them WINNERS_BRACKET;
    consolation games don't count). None before the bracket exists, for sources that don't say which games are
    bracket games, or when the listing isn't one this can read, so the caller seeds its own.

    The newest round listed is the one being played: its teams are the ones still alive, and the next round is
    listed only once this one has results. A first-round bye has no game, so teams missing from a first round
    that is short of the playoff field are the best records not in it.
    """
    s = ctx.s
    k = min(s.settings.playoff_teams, len(s.teams))
    games = [m for m in s.matchups if m.playoff_tier == WINNERS_BRACKET and m.matchup_period in playoff_mps]
    if not games or k < 2:
        return None
    current = max(m.matchup_period for m in games)
    rnd = playoff_mps.index(current)
    rounds = (k - 1).bit_length()
    if rnd >= rounds:
        return None
    units: list[tuple[int, int | None]] = [(m.home_team_id, m.away_team_id) for m in games
                                           if m.matchup_period == current]
    alive = [t for u in units for t in u if t is not None]
    expected = min(k, 2 ** (rounds - rnd))

    def record(tid: int) -> tuple[float, float]:
        t = s.team(tid)
        return (-(t.wins + 0.5 * t.ties) / max(t.wins + t.losses + t.ties, 1), -t.points_for)

    if rnd == 0 and len(alive) < expected:
        byes = sorted((t.id for t in s.teams if t.id not in alive), key=record)[: expected - len(alive)]
        units += [(t, None) for t in byes]
        alive += byes
    if len(alive) != expected or len(set(alive)) != len(alive) or len(units) != 2 ** (rounds - rnd - 1):
        return None
    if any(t not in col for t in alive):
        return None
    # Games in bracket order: the game with the best record's team meets the winner of the game with the worst.
    units.sort(key=lambda u: min(record(t) for t in u if t is not None))
    slots: list[int] = []
    for rank in _bracket_order(len(units)):
        a, b = units[rank - 1]
        slots += [col[a], col[b] if b is not None else -1]
    made = {t for m in games for t in (m.home_team_id, m.away_team_id) if t is not None} | set(alive)
    decided = {(m.matchup_period, frozenset((m.home_team_id, m.away_team_id))):
               m.home_team_id if m.winner == "HOME" else m.away_team_id
               for m in games if m.away_team_id is not None and m.winner in ("HOME", "AWAY")}
    return LiveBracket(field=[col[t] for t in sorted(made, key=record) if t in col], round=rnd, slots=slots,
                       decided=decided)


def _bracket_order(k: int) -> list[int]:
    """Standard seeding order for a bracket of size k (power of two): 1 v k, ..."""
    order = [1]
    while len(order) < k:
        size = len(order) * 2
        order = [x for s in order for x in (s, size + 1 - s)]
    return order


def _margin(mm: MatchupModel, a: int, b: int, mp: int, level_a, level_b, rng: np.random.Generator):
    """Simulated points margin of a over b with each team's projection scaled by its season level. Points
    already scored are fixed: scaling them too replayed a finished week (1,400-1,300 came out a loss in 30% of
    seasons) and blurred a week in progress."""
    ma, sa, va = mm.parts(a, mp)
    mb, sb, vb = mm.parts(b, mp)
    noise = math.sqrt(max(va + vb, 1.0)) * rng.standard_normal(np.shape(level_a))
    return (ma * level_a + sa) - (mb * level_b + sb) + noise


def _simulate_bracket(seeds: np.ndarray, ids: list[int], mm: MatchupModel, playoff_mps: list[int],
                      rng: np.random.Generator, level: np.ndarray | None = None) -> np.ndarray:
    n, k = seeds.shape
    if k < 2:
        return seeds[:, 0] if k else np.full(n, -1)
    size = 1 << (k - 1).bit_length()
    order = _bracket_order(size)  # seed numbers, 1-based; seeds > k are byes
    slots = np.full((n, size), -1)
    for pos, sd in enumerate(order):
        if sd <= k:
            slots[:, pos] = seeds[:, sd - 1]
    return _play_bracket(slots, ids, mm, playoff_mps, rng, level)


def _play_bracket(slots: np.ndarray, ids: list[int], mm: MatchupModel, playoff_mps: list[int],
                  rng: np.random.Generator, level: np.ndarray | None = None,
                  decided: dict[tuple[int, frozenset], int] | None = None) -> np.ndarray:
    """Plays a bracket out from ``slots`` (simulations x slots of team columns, -1 a bye), one round per entry
    of ``playoff_mps``. A game in ``decided`` goes to its real winner."""
    col = {tid: c for c, tid in enumerate(ids)}
    rnd = 0
    pc: dict[tuple, float] = {}
    while slots.shape[1] > 1:
        mp = playoff_mps[rnd] if rnd < len(playoff_mps) else (playoff_mps[-1] if playoff_mps else None)
        a, b = slots[:, 0::2], slots[:, 1::2]
        winner = np.where(b == -1, a, np.where(a == -1, b, -1))
        need = winner == -1
        for i, j in zip(*np.nonzero(need)):
            ta, tb = ids[a[i, j]], ids[b[i, j]]
            real = decided.get((mp, frozenset((ta, tb)))) if decided else None
            if real is not None:
                winner[i, j] = col[real]
                continue
            if level is not None and mp is not None:
                a_won = _margin(mm, ta, tb, mp, level[i, a[i, j]], level[i, b[i, j]], rng) > 0
                winner[i, j] = a[i, j] if a_won else b[i, j]
                continue
            key = (ta, tb, mp)
            if key not in pc:
                pc[key] = mm.p_win(ta, tb, mp) if mp is not None else 0.5
            winner[i, j] = a[i, j] if rng.random() < pc[key] else b[i, j]
        slots = winner
        rnd += 1
    return slots[:, 0]


def season_allplay(ctx: AnalysisContext) -> tuple[dict[int, float], int]:
    """Each team's all-play win rate in the regular-season weeks played (its score against every other team's
    that week, ties as half), and the number of those weeks. A team on a bye sits the week out, on both sides:
    nobody sets a lineup for a week without a game. Empty for category leagues and sources without scores."""
    if not ctx.is_points:
        return {}, 0
    weeks: dict[int, dict[int, float]] = {}
    for m in ctx.s.matchups:
        if m.winner != "UNDECIDED" and m.away_team_id is not None \
                and m.matchup_period <= ctx.s.settings.regular_season_matchups:
            week = weeks.setdefault(m.matchup_period, {})
            week[m.home_team_id], week[m.away_team_id] = m.home_score, m.away_score
    weeks = {mp: week for mp, week in weeks.items() if any(week.values())}
    rates: dict[int, list[float]] = {}
    for week in weeks.values():
        for tid, score in week.items():
            others = [s for o, s in week.items() if o != tid]
            rates.setdefault(tid, []).append(sum((score > s) + 0.5 * (score == s) for s in others) / len(others))
    return {tid: float(np.mean(r)) for tid, r in rates.items()}, len(weeks)


def league_strength(ctx: AnalysisContext, results: dict[int, WindowResult] | None = None,
                    with_sim: bool = True) -> list[TeamStrength]:
    results = results or team_windows(ctx)
    mm = MatchupModel(ctx, results)
    reg = ctx.s.settings.regular_season_matchups
    cur = ctx.s.current_matchup_period
    future_reg = [mp for mp in ctx.remaining_mps(include_playoffs=False) if mp > cur] or \
        [mp for mp in ctx.remaining_mps() if mp >= cur]
    ids = [t.id for t in ctx.s.teams]

    def week_len(mp: int) -> float:
        return max(1.0, len(ctx.s.settings.matchup_periods.get(mp, [])) / 7)

    # Points per week over full future regular-season weeks (normalised to 7 days).
    ppw = {}
    for tid in ids:
        vals = [results[tid].by_mp.get(mp, [0, 0])[0] / week_len(mp) for mp in future_reg]
        ppw[tid] = float(np.mean(vals)) if vals else 0.0
    league_avg = float(np.mean(list(ppw.values()))) if ppw else 0.0

    # All-play expected win rate: over the next few weeks (this one counts what's already scored) and over the
    # rest of the regular season.
    pairs = list(combinations(ids, 2))

    def expected_allplay(mps: list[int]) -> dict[int, float]:
        total = {tid: 0.0 for tid in ids}
        for mp in mps:
            for a, b in pairs:
                p = mm.p_win(a, b, mp)
                total[a] += p
                total[b] += 1 - p
        return {tid: v / max(1, len(mps) * (len(ids) - 1)) for tid, v in total.items()}

    near_mps = [mp for mp in ctx.remaining_mps() if mp >= cur][:NEAR_WEEKS]
    near = expected_allplay(near_mps)
    allplay = expected_allplay(future_reg)

    # The weeks played count for SEASON_WEIGHT of the share of the regular season they make up, the projection
    # for the rest. Both are all-play, so a team isn't moved up or down by which opponents it happened to draw.
    # Without weekly scores all there is to go on is the record.
    so_far, weeks_played = season_allplay(ctx)
    season: dict[int, tuple[float | None, str | None, float]] = {}
    for t in ctx.s.teams:
        played = t.wins + t.losses + t.ties
        if t.id in so_far:
            season[t.id] = so_far[t.id], "all_play", SEASON_WEIGHT * min(1.0, weeks_played / max(reg, 1))
        elif played and not so_far:
            season[t.id] = (t.wins + 0.5 * t.ties) / played, "record", SEASON_WEIGHT * played / max(reg, played)
        else:
            season[t.id] = None, None, 0.0

    def power(tid: int, projected: dict[int, float]) -> float:
        pct, _, weight = season[tid]
        return projected[tid] if pct is None else weight * pct + (1 - weight) * projected[tid]

    sim = simulate_season(ctx, mm, ppw=ppw) if with_sim else {}
    out = []
    for t in ctx.s.teams:
        ts = TeamStrength(team_id=t.id, name=t.name, abbrev=t.abbrev, owner=t.owner_name,
                          power_score=power(t.id, near), near_allplay=near[t.id], near_weeks=len(near_mps),
                          ros_score=power(t.id, allplay), projected_allplay=allplay[t.id], season_pct=season[t.id][0],
                          season_basis=season[t.id][1], season_weight=season[t.id][2],
                          ppw=ppw[t.id], ppw_vs_avg=ppw[t.id] - league_avg,
                          wins=t.wins, losses=t.losses, ties=t.ties)
        if sim:
            for k, v in sim[t.id].items():
                setattr(ts, k, v)
        opp = next(((m.away_team_id if m.home_team_id == t.id else m.home_team_id) for m in ctx.s.matchups
                    if m.matchup_period == cur and t.id in (m.home_team_id, m.away_team_id)), None)
        if opp is not None and cur <= max(ctx.s.settings.matchup_periods or {0: []}):
            my, _ = mm.dist(t.id, cur)
            th, _ = mm.dist(opp, cur)
            ts.current = {"matchup_period": cur, "opponent_id": opp, "proj_score": my, "opp_proj_score": th,
                          "win_prob": mm.p_win(t.id, opp, cur)}
        ts.explanation = explain_team(ctx, t.id, results, ppw, league_avg, mm, future_reg)
        ts.luck_ppw = ts.explanation.get("luck", {}).get("per_week")
        out.append(ts)
    for i, ts in enumerate(sorted(out, key=lambda x: (-x.ros_score, -x.power_score)), 1):
        ts.ros_rank = i
    out.sort(key=lambda x: (-x.power_score, -x.ros_score))
    for i, ts in enumerate(out, 1):
        ts.rank = i
    _add_summaries(ctx, out)
    return out


def explain_team(ctx: AnalysisContext, team_id: int, results: dict[int, WindowResult], ppw: dict[int, float],
                 league_avg: float, mm: MatchupModel, future_reg: list[int]) -> dict:
    res = results[team_id]
    n_days = max(1, len(ctx.days))
    weeks = n_days / 7
    scoring = ctx.scoring
    ex: dict = {}
    # Stat breakdown (points leagues): weekly fantasy points from each scoring stat vs league average.
    if ctx.is_points:
        def by_stat(r: WindowResult) -> dict[str, float]:
            return {k: v / weeks for k, v in scoring.breakdown(r.stats).items()}

        mine = by_stat(res)
        avg = {}
        for r in results.values():
            for k, v in by_stat(r).items():
                avg[k] = avg.get(k, 0.0) + v / len(results)
        ex["stat_breakdown"] = sorted(
            ({"stat": k, "pts_per_week": mine[k], "league_avg": avg[k], "diff": mine[k] - avg[k]} for k in mine),
            key=lambda x: -abs(x["diff"]))
    else:
        cats = ctx.scoring.categories
        others = [t.id for t in ctx.s.teams if t.id != team_id]
        mp = future_reg[0] if future_reg else ctx.s.current_matchup_period
        cat_p = {c: 0.0 for c in cats}
        for o in others:
            for c, p in mm.cat_probs(team_id, o, mp).items():
                cat_p[c] += p / max(1, len(others))
        ex["category_win_prob"] = [{"category": c, "win_prob": p} for c, p in cat_p.items()]
    total = sum(res.points.values()) or 1.0
    top = sorted(res.points.items(), key=lambda x: -x[1])
    ex["players"] = [
        {"player_id": pid, "name": ctx.s.players[pid].name, "per_week": v / weeks, "share": v / total,
         "starts": res.starts.get(pid, 0.0), "games": res.games.get(pid, 0.0)}
        for pid, v in top
    ]
    # Luck (points leagues): how far each player's points this season ran above or below what his chances were
    # worth (xFP), at the rate the optimal lineups will start him, so it reads in points per week like the rest.
    if ctx.is_points:
        luck = []
        for pid, starts in res.starts.items():
            pr = ctx.proj[pid]
            if pr.xfp_pg is not None and starts > 0:
                luck_pg = pr.tracked_fp_pg - pr.xfp_pg
                luck.append({"player_id": pid, "name": pr.name, "luck_pg": luck_pg, "per_week": luck_pg * starts / weeks})
        ex["luck"] = {"per_week": sum(x["per_week"] for x in luck) if luck else None,
                      "players": sorted(luck, key=lambda x: -abs(x["per_week"]))}
    all_empty =[r.empty_slot_games / weeks for r in results.values()]
    all_bench = [r.bench_games / weeks for r in results.values()]
    ex["depth"] = {
        "empty_slots_per_week": res.empty_slot_games / weeks,
        "league_avg_empty": float(np.mean(all_empty)),
        "bench_games_per_week": res.bench_games / weeks,
        "league_avg_bench": float(np.mean(all_bench)),
    }
    roster = ctx.team_roster(team_id)
    inj = []
    for pid in roster:
        pr = ctx.proj[pid]
        if pr.games_out > 0:
            inj.append({"player_id": pid, "name": pr.name, "status": ctx.s.players[pid].injury_status,
                        "games_out": pr.games_out, "fp_lost": pr.games_out * pr.fp_pg * pr.availability})
    ex["injuries"] = sorted(inj, key=lambda x: -x["fp_lost"])
    games_week = sum(res.games.values()) / weeks
    league_games = float(np.mean([sum(r.games.values()) / weeks for r in results.values()]))
    ex["schedule"] = {"player_games_per_week": games_week, "league_avg": league_games}
    return ex


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _add_summaries(ctx: AnalysisContext, teams: list[TeamStrength]) -> None:
    for ts in teams:
        ex = ts.explanation
        bits = []
        if ts.near_weeks:
            ahead = "this week" if ts.near_weeks == 1 else f"over the next {ts.near_weeks} weeks"
            bits.append(f"Ranks {_ordinal(ts.rank)} {ahead} and {_ordinal(ts.ros_rank)} over the rest of the season")
        if ctx.is_points:
            bits.append(f"{'projects' if bits else 'Projects'} {ts.ppw:,.0f} pts/week the rest of the way "
                        f"({ts.ppw_vs_avg:+,.0f} vs league average)")
            sb = [s for s in ex.get("stat_breakdown", []) if abs(s["diff"]) >= 5]
            pos = [s for s in sb if s["diff"] > 0][:2]
            neg = [s for s in sb if s["diff"] < 0][:2]
            if pos:
                bits.append("edges in " + ", ".join(f"{s['stat']} ({s['diff']:+.0f})" for s in pos))
            if neg:
                bits.append("trails in " + ", ".join(f"{s['stat']} ({s['diff']:+.0f})" for s in neg))
        else:
            cw = sorted(ex.get("category_win_prob", []), key=lambda x: -x["win_prob"])
            if cw:
                bits.append("strongest in " + ", ".join(c["category"] for c in cw[:3]))
                bits.append("weakest in " + ", ".join(c["category"] for c in cw[-2:]))
        d = ex.get("depth", {})
        if d and d["empty_slots_per_week"] > d["league_avg_empty"] + 2:
            bits.append(f"leaves {d['empty_slots_per_week']:.0f} starting slots empty per week")
        if ex.get("injuries"):
            worst = ex["injuries"][0]
            bits.append(f"injury drag from {worst['name']} (~{worst['games_out']:.0f} games)")
        sched = ex.get("schedule", {})
        if sched and abs(sched["player_games_per_week"] - sched["league_avg"]) >= 1.5:
            more = sched["player_games_per_week"] > sched["league_avg"]
            bits.append(("favourable" if more else "light") + " schedule volume")
        if ts.season_weight > 0:
            rec = f"{ts.wins}-{ts.losses}" + (f"-{ts.ties}" if ts.ties else "")
            if ts.season_basis == "all_play":
                bits.append(f"{rec}, with weekly scores that beat {ts.season_pct:.0%} of the league so far "
                            f"({ts.season_weight:.0%} of the power score)")
            else:
                bits.append(f"the {rec} record counts for {ts.season_weight:.0%} of the power score")
        ex["summary"] = "; ".join(bits) + "."
