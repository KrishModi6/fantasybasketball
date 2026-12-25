"""Monte Carlo matchup simulator.

Simulates a head-to-head week box score by box score, rather than with the
Normal approximation used for season-long rankings:

  * Each player-game: does he play (availability / injury), a role shock that
    scales every stat together, then the box-score events of fbb/boxscore.py.
    Makes and misses are drawn separately, so FG% emerges naturally.
  * Each day the lineup is set from expected values (as a manager would) and,
    because lineups lock at tip-off, a starter who sits is replaced by the best
    eligible bench player who does play.
  * Points leagues sum fantasy points; category leagues compare every category
    (percentages from simulated makes and attempts) and count categories won.

Totals already scored in the current matchup are added when the source
provides them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import context as _context
from .boxscore import (  # noqa: F401 (event_rates and fp_weights are re-exported)
    _E, EVENTS, SHOOTING, STATS, event_rates, events_to_stats, fp_weights, stat_vector,
)
from .constants import LOWER_IS_BETTER, RATIO_STATS
from .rosters import SeasonRoster, season_roster
from .context import AnalysisContext, Returns
from .lineup import solve_day

DEFAULT_SIMS = 10_000
MAX_SIMS = 20_000
MAX_STANDARD_ERROR = 0.01  # a win chance is reported as settled when the simulation's own error is under a point
KEY_PLAYERS = 6
# Multiplies the calibrated role-shock variance. x1.4 helped less than the week-level shocks in fbb/context.py,
# which the simulator draws below (scripts/backtest_sims.py).
ROLE_SHOCK_SCALE = 1.0


@dataclass
class _Player:
    pid: str
    lam: np.ndarray
    shape: float  # Gamma shape of the role shock (mean 1, variance 1/shape)


@dataclass
class _Day:
    period: int
    cands: list[int]  # indices into the team's player list
    p: np.ndarray
    back: np.ndarray  # the chance each candidate is back from an absence by then, 1 when he isn't out
    form: np.ndarray  # expected output relative to each candidate's projection (AnalysisContext.form)
    left: np.ndarray  # share of each candidate's game still to be played (AnalysisContext.today_left)
    # Candidates there might be no room for once an injured teammate is back: (candidate position, the injured it depends
    # on, the chance each is back by then, how many can be out without making room for him, and the chance that at least
    # 1, 2, ... of the players healthy today are out by then: AnalysisContext.hurt_later).
    pushed: list[tuple[int, list[int], np.ndarray, int, np.ndarray]]
    starters: list[tuple[int, int]]  # (candidate position, slot index)
    fill_order: dict[int, list[int]]  # slot index -> eligible bench candidate positions, best first


class MatchupSimulator:
    def __init__(self, ctx: AnalysisContext, seed: int = 2027):
        self.ctx = ctx
        self.rng = np.random.default_rng(seed)
        self.w_fp = ctx.w_fp
        self._exclude: set[str] = set()

    # -- setup ---------------------------------------------------------------------

    def _player(self, pid: str) -> _Player:
        lam, v = self.ctx.events(pid)
        return _Player(pid=pid, lam=lam, shape=1.0 / (v * ROLE_SHOCK_SCALE))

    def _plan(self, roster: list[str], days: list[int], exclude: set[str], team_id: int | None = None,
              leaves: dict[str, int] | None = None, joins: dict[str, int] | None = None) -> tuple[list[_Player], list[_Day]]:
        ctx = self.ctx
        leaves = leaves or {}
        # A player gone before the week starts takes no part in it.
        players = [self._player(pid) for pid in roster if pid in ctx.proj and leaves.get(pid, math.inf) > days[0]]
        # As in project_window: a full team drops its weakest player once an injured one is back, unless another is out.
        returns = ctx.returns(team_id, roster, leaves, joins) if team_id is not None else Returns()
        stays = [ctx.stays(pl.pid, returns) or {} for pl in players]
        index = {pl.pid: i for i, pl in enumerate(players)}
        plans = []
        n_slots = ctx.slots.n
        today = ctx.s.current_period
        tonight = team_id is not None and today in days
        locked = ctx.locked_today(team_id) if tonight else {}
        under_way = ctx.under_way(team_id) if tonight else {}
        for d in days:
            held = locked if d == today else {}
            taken = sum(1 << j for j in held.values() if j is not None)
            fixed: dict[int, int] = {}
            cands, probs, backs, forms, items, pushed = [], [], [], [], [], []
            goes = returns.on(d)
            for i, pl in enumerate(players):
                started = d == today and pl.pid in under_way  # his team's tonight, over its limit or not
                here = 1.0 if started else stays[i].get(d, 1.0)
                gone = pl.pid in exclude or here < 1e-6 or d < ctx.first_day(pl.pid)
                prob = 0.0 if gone else ctx.p_play(pl.pid).get(d, 0.0)
                if prob > 0 and held.get(pl.pid, 0) is not None:  # None: locked on the bench
                    f = ctx.form(pl.pid).get(d, 1.0)
                    if pl.pid in held:
                        fixed[len(cands)] = held[pl.pid]
                    else:
                        items.append((len(cands), ctx.value_pg[pl.pid] * f * prob * here, ctx.mask[pl.pid] & ~taken))
                    if pl.pid in goes and not started:
                        injured, spare, healthy = goes[pl.pid]
                        injured, at = [p for p in injured if p in index], ctx.days.index(d)
                        back = np.array([ctx.returned(p)[at] for p in injured])
                        pushed.append((len(cands), [index[p] for p in injured], back, spare, ctx.hurt_later(healthy)[1:, at]))
                    cands.append(i)
                    probs.append(prob)
                    backs.append(ctx.back_by(pl.pid).get(d, 1.0))
                    forms.append(f)
            if not cands:
                continue
            assigned = solve_day(items, n_slots)
            starters = sorted([*assigned.items(), *fixed.items()], key=lambda x: x[1])
            bench = sorted((k for k in range(len(cands)) if k not in assigned and k not in fixed),
                           key=lambda k: -ctx.value_pg[players[cands[k]].pid])
            fill = {}
            for k, j in starters:  # nobody can take the slot of a player whose game has started
                fill[j] = [] if k in fixed else [b for b in bench if ctx.mask[players[cands[b]].pid] >> j & 1]
            left = np.array([ctx.today_left(players[i].pid) if d == today else 1.0 for i in cands])
            plans.append(_Day(period=d, cands=cands, p=np.array(probs), back=np.array(backs), form=np.array(forms),
                              left=left, pushed=pushed, starters=starters, fill_order=fill))
        return players, plans

    # -- simulation -----------------------------------------------------------------

    def _simulate_team(self, players: list[_Player], plans: list[_Day], n: int, late_cv: float = 0.0):
        E = len(EVENTS)
        totals = np.zeros((n, E))
        contrib = np.zeros((n, len(players)))  # fantasy points by player
        starts = np.zeros(len(players))
        games = np.zeros(len(players))
        by_day = []
        # Week-level levels (mean 1) shared by each player's games, and by the whole roster.
        week = team = None
        if _context.PLAYER_WEEK_CV > 0:
            k_w = 1.0 / _context.PLAYER_WEEK_CV ** 2
            week = self.rng.gamma(k_w, 1.0 / k_w, size=(n, len(players)))
        team_cv = math.hypot(self.ctx.team_week_cv(), late_cv)
        if team_cv > 0:
            k_t = 1.0 / team_cv ** 2
            team = self.rng.gamma(k_t, 1.0 / k_t, size=n)
        # A category league also turns on percentages, so there each player's shooting has a level for the week.
        shoot = None
        if not self.ctx.is_points and players:
            lam = np.stack([p.lam for p in players])
            shoot = np.zeros((n, len(players), E))
            for made, missed, sd in SHOOTING:
                m, x = lam[:, _E[made]], lam[:, _E[missed]]
                shift = np.clip(sd * (m + x) * self.rng.standard_normal((n, len(players))), -m, x)
                shoot[:, :, _E[made]], shoot[:, :, _E[missed]] = shift, -shift
        # An injured player comes back once and stays back: one draw a week for him, not one a game.
        returns = self.rng.random((n, len(players)))
        # So does whoever gets hurt before a later week: one draw for how many of a team's players that is.
        hurt = self.rng.random(n) if any(later.any() for day in plans for *_, later in day.pushed) else np.ones(n)
        for day in plans:
            k = len(day.cands)
            lam = np.stack([players[i].lam for i in day.cands])  # (k, E)
            shapes = np.array([players[i].shape for i in day.cands]) * np.maximum(day.left, 1e-6)
            plays = (self.rng.random((n, k)) < day.p / day.back) & (returns[:, day.cands] < day.back)
            for pos, injured, back, spare, later in day.pushed:
                out = (returns[:, injured] >= back).sum(axis=1) + (hurt[:, None] < later).sum(axis=1)
                plays[:, pos] &= out > spare
            shock = self.rng.gamma(shapes, 1.0 / shapes, size=(n, k)) * day.form
            if week is not None:
                shock *= week[:, day.cands]
            if team is not None:
                shock *= team[:, None]
            rate = lam[None, :, :] if shoot is None else lam[None, :, :] + shoot[:, day.cands]
            counts = self.rng.poisson(rate * shock[:, :, None])  # (n, k, E)
            # A double-double or triple-double happens once a game or not at all, at the projected rate (a Poisson
            # count capped at one would fall short of it: 0.39 a game for a player projected at 0.5).
            for e in (_E["DD"], _E["TD"]):
                counts[:, :, e] = self.rng.random((n, k)) < np.minimum(lam[:, e] * day.form, 1.0)
            use = np.zeros((n, k), dtype=bool)
            for pos, _ in day.starters:
                use[:, pos] = plays[:, pos]
            for pos, j in day.starters:
                vacancy = ~plays[:, pos]
                for b in day.fill_order[j]:
                    if not vacancy.any():
                        break
                    take = vacancy & plays[:, b] & ~use[:, b]
                    use[:, b] |= take
                    vacancy &= ~take
            used_counts = counts * use[:, :, None]
            day_events = used_counts.sum(axis=1)
            totals += day_events
            fp = used_counts @ self.w_fp  # (n, k)
            for pos, i in enumerate(day.cands):
                contrib[:, i] += fp[:, pos]
                starts[i] += use[:, pos].mean() * day.left[pos]
                games[i] += plays[:, pos].mean() * day.left[pos]
            by_day.append({"period": day.period, "mean": float((day_events @ self.w_fp).mean()),
                           "games": float(plays.sum(axis=1).mean()), "starts": float(use.sum(axis=1).mean())})
        return totals, contrib, starts, games, by_day

    def _accrued(self, team_id: int, mp: int) -> tuple[float, dict[str, float]]:
        if mp != self.ctx.s.current_matchup_period:
            return 0.0, {}
        for m in self.ctx.s.matchups:
            if m.matchup_period != mp:
                continue
            if m.home_team_id == team_id:
                return m.home_score, dict(m.home_stats)
            if m.away_team_id == team_id:
                return m.away_score, dict(m.away_stats)
        return 0.0, {}

    def simulate(self, team_a: int, team_b: int, mp: int, exclude: set[str] | None = None,
                 n: int = DEFAULT_SIMS) -> dict:
        ctx = self.ctx
        if team_a == team_b:
            raise ValueError("Pick two different teams")
        days = ctx.matchup_days(mp)
        if not days:
            raise ValueError("That matchup period has already been played")
        n = int(np.clip(n, 500, MAX_SIMS))
        exclude = set(exclude or ())
        self._exclude = exclude
        sides = []
        for tid in (team_a, team_b):
            # A later week is played with the roster the team will have then (fbb/rosters.py), as on Rankings.
            later = mp > ctx.s.current_matchup_period
            r = season_roster(ctx, tid, ctx.team_roster(tid)) if later else SeasonRoster(ctx.team_roster(tid))
            players, plans = self._plan(r.roster, days, exclude, tid, r.leaves, r.joins)
            totals, contrib, starts, games, by_day = self._simulate_team(players, plans, n, ctx.late_week_cv(mp))
            acc_pts, acc_stats = self._accrued(tid, mp)
            sides.append({"team_id": tid, "players": players, "totals": totals, "contrib": contrib,
                          "starts": starts, "games": games, "by_day": by_day, "acc_pts": acc_pts,
                          "acc_stats": acc_stats})

        if ctx.is_points:
            scores = [s["totals"] @ self.w_fp + s["acc_pts"] for s in sides]
            a_win = scores[0] > scores[1]
            tie = scores[0] == scores[1]
            cats = None
        else:
            a_win, tie, cats = self._categories(sides)
            scores = [s["totals"] @ self.w_fp for s in sides]  # production in FP terms, for display only
        b_win = ~a_win & ~tie
        result = {
            "matchup_period": mp,
            "is_current": mp == ctx.s.current_matchup_period,
            "is_playoff": mp > ctx.s.settings.regular_season_matchups,
            "days_simulated": len(days),
            "start": _iso(ctx, days[0]),
            "end": _iso(ctx, days[-1]),
            "sims": n,
            "scoring": "points" if ctx.is_points else "categories",
            "tie_prob": float(tie.mean()),
            "precision": _precision(a_win + 0.5 * tie),
            "excluded": sorted(exclude),
            "teams": [],
        }
        lo = float(min(np.percentile(s, 0.5) for s in scores))
        hi = float(max(np.percentile(s, 99.5) for s in scores))
        edges = np.linspace(lo, hi, 33)
        result["bins"] = [float(x) for x in edges]
        for side, score, win in zip(sides, scores, (a_win, b_win)):
            result["teams"].append(self._side_summary(side, score, win, edges, days))
        margin = scores[0] - scores[1]
        m_lo, m_hi = np.percentile(margin, [0.5, 99.5])
        m_edges = np.linspace(min(m_lo, -1.0), max(m_hi, 1.0), 33)
        result["margin"] = {
            "mean": float(margin.mean()), "p10": float(np.percentile(margin, 10)), "p90": float(np.percentile(margin, 90)),
            "bins": [float(x) for x in m_edges],
            "hist": np.histogram(np.clip(margin, m_edges[0], m_edges[-1]), m_edges)[0].tolist(),
        }
        if cats is not None:
            result["categories"] = cats
        # Who the week turns on: how much more often his team wins in his best quarter of weeks than in his worst.
        result["key_players"] = sorted(
            ({"team_id": t["team_id"], "player_id": p["player_id"], "name": p["name"], "swing": p["swing"], "mean": p["mean"]}
             for t in result["teams"] for p in t["players"] if p["swing"] > 0), key=lambda p: -p["swing"])[:KEY_PLAYERS]
        return result

    def _categories(self, sides):
        cats = self.ctx.scoring.categories
        stats = [events_to_stats(s["totals"]) for s in sides]
        n = len(sides[0]["totals"])
        won = [np.zeros(n) for _ in sides]
        accrued = [dict(zip(STATS, stat_vector(s["acc_stats"]))) for s in sides]
        rows, results = [], []
        for c in cats:
            modelled = c in RATIO_STATS or c in STATS
            vals = []
            for st, acc in zip(stats, accrued):
                if c in RATIO_STATS:
                    num, den = RATIO_STATS[c]
                    made = (st[num] + acc.get(num, 0.0) if num != "EFGM" else
                            st["EFGM"] + acc.get("FGM", 0.0) + 0.5 * acc.get("3PM", 0.0))
                    att = st[den] + acc.get(den, 0.0)
                    vals.append(np.where(att > 0, made / np.maximum(att, 1e-9), 0.0))
                else:
                    vals.append(st.get(c, np.zeros(len(st["PTS"]))) + acc.get(c, 0.0))
            a, b = vals
            if c in LOWER_IS_BETTER:
                a_c, b_c = a < b, b < a
            else:
                a_c, b_c = a > b, b > a
            if not modelled:  # nothing to project it from: a coin flip, not a tie
                a_c = self.rng.random(n) < 0.5
                b_c = ~a_c
            level = ~(a_c | b_c)
            won[0] += a_c + 0.5 * level
            won[1] += b_c + 0.5 * level
            results.append(a_c.astype(int) - b_c.astype(int))
            rows.append({"category": c, "modelled": modelled, "a_mean": float(a.mean()), "b_mean": float(b.mean()),
                         "a_p10": float(np.percentile(a, 10)), "a_p90": float(np.percentile(a, 90)),
                         "b_p10": float(np.percentile(b, 10)), "b_p90": float(np.percentile(b, 90)),
                         "a_win": float(a_c.mean()), "b_win": float(b_c.mean()), "tie": float(level.mean())})
        a_win = won[0] > won[1]
        tie = won[0] == won[1]
        # A category decides the matchup when turning its result around would change who wins.
        margin = np.sum(results, axis=0)
        for row, r in zip(rows, results):
            row["decides"] = float((np.sign(margin - 2 * r) != np.sign(margin)).mean())
        close = sorted((r for r in rows if r["modelled"]), key=lambda r: abs(r["a_win"] - r["b_win"]))
        deciding = sorted((r for r in rows if r["modelled"]), key=lambda r: -r["decides"] * (1 - abs(r["a_win"] - r["b_win"])))
        dist = np.bincount(np.round(won[0]).astype(int), minlength=len(cats) + 1)[: len(cats) + 1]
        return a_win, tie, {"rows": rows, "a_cats_won_dist": (dist / dist.sum()).tolist(),
                            "most_competitive": [r["category"] for r in close[:3]],
                            "deciding": [r["category"] for r in deciding[:3]],
                            "a_cats_mean": float(won[0].mean()), "b_cats_mean": float(won[1].mean())}

    def _side_summary(self, side, score, win, edges, days) -> dict:
        ctx = self.ctx
        t = ctx.s.team(side["team_id"])
        own = set(ctx.team_roster(side["team_id"]))
        q = np.percentile(score, [10, 25, 50, 75, 90])
        players = []
        for i, pl in enumerate(side["players"]):
            c = side["contrib"][:, i]
            pr = ctx.proj[pl.pid]
            swing = 0.0
            if c.std() > 1e-9:
                hi = c >= np.percentile(c, 75)
                lo = c <= np.percentile(c, 25)
                if 0 < hi.mean() < 1 and 0 < lo.mean() < 1:
                    swing = float(win[hi].mean() - win[lo].mean())
            players.append({
                "player_id": pl.pid, "name": pr.name, "pro_team": pr.pro_team, "positions": pr.positions,
                "injury_status": ctx.s.players[pl.pid].injury_status, "excluded": pl.pid in self._exclude,
                "pickup": pl.pid not in own,  # a typical waiver pickup in an open, streamed or IR spot, a later week
                "games": float(side["games"][i]), "starts": float(side["starts"][i]),
                "mean": float(c.mean()), "p10": float(np.percentile(c, 10)), "p90": float(np.percentile(c, 90)),
                "swing": swing,
            })
        players.sort(key=lambda r: -r["mean"])
        by_day = []
        for d in side["by_day"]:
            dt = ctx.s.schedule.period_dates.get(d["period"])
            by_day.append({**d, "date": dt.isoformat() if dt else None})
        return {
            "team_id": t.id, "name": t.name, "abbrev": t.abbrev, "owner": t.owner_name,
            "win_prob": float(win.mean()), "accrued": side["acc_pts"] if ctx.is_points else None,
            "mean": float(score.mean()), "sd": float(score.std()),
            "p10": float(q[0]), "p25": float(q[1]), "median": float(q[2]), "p75": float(q[3]), "p90": float(q[4]),
            "hist": np.histogram(np.clip(score, edges[0], edges[-1]), edges)[0].tolist(),  # tails in edge bins
            "games": float(sum(d["games"] for d in side["by_day"])),
            "starts": float(sum(d["starts"] for d in side["by_day"])),
            "players": players, "by_day": by_day,
        }


def _precision(outcome: np.ndarray) -> dict:
    """How settled a simulated win chance is: its standard error, and how far the two halves of the run disagree
    in those units. This is only the simulation's own error. How far the projections can be off is already in the
    chance itself."""
    n = len(outcome)
    se = float(outcome.std() / np.sqrt(n))
    halves = float(outcome[: n // 2].mean() - outcome[n // 2:].mean())
    return {"standard_error": se, "half_gap": halves, "converged": se <= MAX_STANDARD_ERROR and abs(halves) <= 4 * 2 * max(se, 1e-9)}


def _iso(ctx: AnalysisContext, period: int) -> str | None:
    d = ctx.s.schedule.period_dates.get(period)
    return d.isoformat() if d else None


def week_options(ctx: AnalysisContext) -> list[dict]:
    """Matchup periods that still have days to play, for the simulator's week picker."""
    out = []
    for mp in ctx.remaining_mps():
        days = ctx.s.settings.matchup_periods.get(mp, [])
        out.append({
            "matchup_period": mp,
            "start": _iso(ctx, days[0]) if days else None,
            "end": _iso(ctx, days[-1]) if days else None,
            "is_current": mp == ctx.s.current_matchup_period,
            "is_playoff": mp > ctx.s.settings.regular_season_matchups,
            "is_final": False,
        })
    return out


def finished_weeks(ctx: AnalysisContext) -> list[dict]:
    """Matchup periods already played (oldest first), so the week picker can show their results too."""
    out = []
    for mp, days in sorted(ctx.s.settings.matchup_periods.items()):
        if not days or max(days) >= ctx.s.current_period:
            continue
        out.append({
            "matchup_period": mp,
            "start": _iso(ctx, days[0]),
            "end": _iso(ctx, days[-1]),
            "is_current": False,
            "is_playoff": mp > ctx.s.settings.regular_season_matchups,
            "is_final": True,
        })
    return out


def categories_won(home: dict[str, float], away: dict[str, float], categories: list[str]) -> tuple[int, int]:
    """How many categories each side won, from the totals of a finished week."""
    def total(stats: dict[str, float], c: str) -> float:
        if c in RATIO_STATS and c not in stats:
            made, tried = RATIO_STATS[c]
            return stats.get(made, 0.0) / max(stats.get(tried, 0.0), 1.0)
        return stats.get(c, 0.0) * (-1 if c in LOWER_IS_BETTER else 1)

    pairs = [(total(home, c), total(away, c)) for c in categories]
    return sum(h > a for h, a in pairs), sum(a > h for h, a in pairs)


def week_results(ctx: AnalysisContext, mp: int) -> list[dict]:
    """A finished week's final scores and winners, as ESPN recorded them. In a category league the score is the
    categories won, counted here when ESPN hasn't filled it in."""
    rows = []
    for m in ctx.s.matchups:
        if m.matchup_period != mp or m.away_team_id is None:
            continue
        winner, home, away = m.winner, m.home_score, m.away_score
        if not ctx.is_points and not home and not away and m.home_stats and m.away_stats:
            home, away = categories_won(m.home_stats, m.away_stats, ctx.scoring.categories)
        if winner == "UNDECIDED":  # ESPN closes a week's results a few hours after its last game
            winner = "HOME" if home > away else "AWAY" if away > home else "TIE"
        rows.append({
            "home_id": m.home_team_id, "away_id": m.away_team_id,
            "home_name": ctx.s.team(m.home_team_id).name, "away_name": ctx.s.team(m.away_team_id).name,
            "home_score": home, "away_score": away, "winner": winner,
            # Playoff weeks also have consolation games; only the winners bracket decides the title.
            "consolation": m.is_playoff and m.playoff_tier not in (None, "WINNERS_BRACKET"),
        })
    return rows
