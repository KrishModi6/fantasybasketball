"""Backtest of the trade analyzer: does a projected gain come true, and how sure can the app be of it?

Uses the synthetic leagues and out-of-sample weekly projections of scripts/backtest_sims.py (2023-24 to
2025-26: every week's projections see only the games before it). At several points of each season it proposes
trades between random teams, has the app's own TradeEvaluator score them, then plays the rest of the real season
twice for each team, once with the roster it would have had after the trade and once with the one it would have
had without it. Each week is scored with the real box scores, its daily lineups set from that week's projections by
a manager who knows who's playing (backtest_sims.real_score). The difference between the two is what the trade
really did.

That gives, for every side of every trade, a projected change and a real one, which is what is needed to check

  * the direction: how often a projected gain was a real gain
  * the spread: how far the real change lands from the projected one, and so the chance a trade helps
    (fbb/uncertainty.py), checked on a season its settings weren't fitted on
  * the labels: what trades called a strong win, a slight advantage and so on really did

What it can't show: the synthetic managers hold their rosters for the rest of the season after the trade, which
real ones don't, and every league in a season shares the same real games, so the sample is three seasons.

  python -m scripts.backtest_sims prepare                         # once: projections and outcomes
  python -m scripts.backtest_trades run --season 2026 --leagues 0-3 --out results/
  python -m scripts.backtest_trades report results/
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import scripts.backtest_sims as B  # noqa: E402
from fbb.boxscore import STATS, CategoryScale  # noqa: E402
from fbb.constants import IR_STATUSES  # noqa: E402
from fbb.context import AnalysisContext  # noqa: E402
from fbb.models import ScoringSettings  # noqa: E402
from fbb.rosters import SeasonRoster  # noqa: E402
from fbb.trades import TradeEvaluator  # noqa: E402

CHECKPOINTS = (3, 7, 11, 15)  # trades are proposed at the start of these weeks
TRADES = 40  # per league and checkpoint
NINE_CAT = ["PTS", "REB", "AST", "STL", "BLK", "3PM", "FG%", "FT%", "TO"]
SIZES = ((1, 1), (1, 1), (2, 2), (2, 1), (1, 2), (3, 3))  # 1-for-1 twice as often


def propose(rng: np.random.Generator, ctx: AnalysisContext, value: dict[str, float]) -> tuple[int, int, list[str], list[str]] | None:
    """A random trade between two teams. Half are matched on value (the ones people propose), half aren't."""
    a, b = (int(x) for x in rng.choice([t.id for t in ctx.s.teams], 2, replace=False))
    n_a, n_b = SIZES[rng.integers(len(SIZES))]
    ra = [p for p in ctx.team_roster(a) if value[p] > 0]
    rb = [p for p in ctx.team_roster(b) if value[p] > 0]
    if len(ra) < n_a or len(rb) < n_b:
        return None
    matched = rng.random() < 0.5
    for _ in range(60):
        give = [str(p) for p in rng.choice(ra, n_a, replace=False)]
        get = [str(p) for p in rng.choice(rb, n_b, replace=False)]
        va, vb = sum(value[p] for p in give), sum(value[p] for p in get)
        if not matched or min(va, vb) >= 0.85 * max(va, vb):
            return a, b, give, get
    return None


class Weeks:
    """The rest of a season week by week, for scoring any roster on what really happened."""

    def __init__(self, season: B.Season, ctx: AnalysisContext, mp: int, rosters: dict[int, SeasonRoster]):
        self.season = season
        self.scale = None if ctx.is_points else CategoryScale(ctx.scoring.categories)
        self.rosters = rosters
        self.ctxs: list[AnalysisContext] = []
        for week in sorted(season.proj):
            if week < mp:
                continue
            snap = ctx.s.model_copy(update={
                "players": season.players[week], "current_period": season.mps[week][0], "current_matchup_period": week})
            self.ctxs.append(AnalysisContext(snap, season.proj[week]))
        self.cache: dict[tuple, np.ndarray] = {}

    def _real(self, c: AnalysisContext, team_id: int, r: SeasonRoster, actual=None):
        """What a roster really did in one week. On it: streamers for the first week, the pickups their spots count as
        after it. On IR: whoever is in the slot, or else an injured player. A player who's healthy by a later week is out
        of the slot, which goes to the next one hurt. When he kept it all season, trades that sent such a player away
        looked 9 to 13 points a week better than they were."""
        days = c.matchup_days(c.s.current_matchup_period)
        roster = [p for p in r.roster if p in c.proj and r.joins.get(p, 0) <= days[0] < r.leaves.get(p, math.inf)]
        out = {p for p in roster if c.s.players[p].injury_status in IR_STATUSES}
        slot = {e.player_id for e in c.s.team(team_id).roster if e.slot == "IR" and (e.player_id in out or c is self.ctxs[0])}
        hurt = sorted((p for p in roster if p in slot or p in out), key=lambda p: p not in slot)
        on_ir = set(hurt[: c.s.settings.roster_slots.get("IR", 0)])
        return B.real_score(self.season, roster, on_ir, days, c.value_pg, actual)[0]

    def points(self, team_id: int, r: SeasonRoster) -> np.ndarray:
        """A roster's real points in each week left, with lineups set from that week's projections."""
        key = (team_id, *r.key())
        if key not in self.cache:
            self.cache[key] = np.array([self._real(c, team_id, r) for c in self.ctxs])
        return self.cache[key]

    def totals(self, team_id: int, r: SeasonRoster) -> np.ndarray:
        """A roster's real category values in each week left (weeks x categories, higher is better)."""
        key = (team_id, *r.key())
        if key not in self.cache:
            rows = []
            for c in self.ctxs:
                box = self._real(c, team_id, r, self.season.box)
                rows.append(self.scale.values(box if isinstance(box, np.ndarray) else np.zeros(len(STATS)))[0] * self.scale.sign)
            self.cache[key] = np.array(rows)
        return self.cache[key]

    def output(self, team_id: int, r: SeasonRoster) -> np.ndarray:
        """What a roster really produced each week: points, or categories won against the average other team."""
        if self.scale is None:
            return self.points(team_id, r)
        mine = self.totals(team_id, r)
        won = [(mine > t) + 0.5 * (mine == t) for o, other in self.rosters.items() if o != team_id
               for t in [self.totals(o, other)]]
        return np.mean(won, axis=0).sum(axis=1)


def run_league(season: B.Season, league: int, trades: int = TRADES) -> list[dict]:
    rng = np.random.default_rng([season.season, league, 77])
    rosters = B.draft(season, np.random.default_rng([season.season, league]))
    ir: dict[int, str | None] = {tid: None for tid in rosters}
    records = {tid: [0, 0, 0] for tid in rosters}
    schedule = B.round_robin_schedule()
    rows = []
    for mp in range(1, max(CHECKPOINTS) + 1):
        if mp > 1:
            B.manage(season, mp, rosters, ir, rng)
        if mp not in CHECKPOINTS:
            continue
        snap = season.snapshot(mp, rosters, ir, records, schedule, {})
        ctx = AnalysisContext(snap, season.proj[mp])
        ev = TradeEvaluator(ctx)
        weeks = Weeks(season, ctx, mp, {t.id: ev.baseline(t.id) for t in snap.teams})
        value = {pid: ev.values[pid]["ros_value"] for t in snap.teams for pid in ctx.team_roster(t.id)}
        for _ in range(trades):
            pick = propose(rng, ctx, value)
            if pick is None:
                continue
            a, b, give, get = pick
            try:
                sides, rosters_after = ev._trade_sides([a, b], {a: {p: b for p in give}, b: {p: a for p in get}},
                                               {a: get, b: give})
            except ValueError:
                continue
            for s in sides:
                was, now = ev.base[s.team_id], ev._window(s.team_id, rosters_after[s.team_id])
                real = weeks.output(s.team_id, rosters_after[s.team_id]) - weeks.output(s.team_id, ev.baseline(s.team_id))
                moved = []
                for p, w, sign in [(p, was, -1) for p in s.outgoing] + [(p, now, 1) for p in s.incoming]:
                    pr = ctx.proj[p]
                    moved.append({"id": p, "sign": sign, "points": w.points.get(p, 0.0), "starts": w.starts.get(p, 0.0),
                                  "fp": pr.fp_pg, "sd": pr.fp_sd, "gp": pr.games_played, "out": pr.games_lost,
                                  "avail": pr.availability})
                rows.append({
                    "season": season.season, "league": league, "mp": mp, "size": f"{len(give)}-{len(get)}",
                    "weeks": len(ctx.days) / 7, "before": s.before_ros, "pred": s.delta_ros, "pct": s.delta_pct,
                    "real": float(real.sum()), "p_gain": getattr(s, "p_gain", None), "grade": getattr(s, "grade", None),
                    "sd": s.delta_sd_per_week * (len(ctx.days) / 7 if ctx.is_points else max(len(ev.yard().mps), 1)),
                    "moved": moved})
    return rows


# -- report -------------------------------------------------------------------------------------------

def load(paths: list[Path]) -> list[dict]:
    rows = []
    for path in paths:
        for f in sorted(path.glob("*.json.gz")) if path.is_dir() else [path]:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                rows.extend(json.load(fh))
    return rows


def report(rows: list[dict]) -> None:
    pred, real = np.array([r["pred"] for r in rows]), np.array([r["real"] for r in rows])
    weeks = np.array([r["weeks"] for r in rows])
    print(f"{len(rows)} sides of trades, seasons {sorted({r['season'] for r in rows})}")
    print(f"correlation of projected and real change {np.corrcoef(pred, real)[0, 1]:.2f}; "
          f"slope {np.polyfit(pred, real, 1)[0]:.2f}; RMSE {math.sqrt(((pred - real) ** 2 / weeks ** 2).mean()):.1f} pts/week")
    print("\nprojected change   sides   right direction   projected/wk   real/wk")
    pw = pred / weeks
    for lo, hi in ((0, 5), (5, 10), (10, 20), (20, 40), (40, 80), (80, 1e9)):
        m = (np.abs(pw) >= lo) & (np.abs(pw) < hi)
        if m.sum():
            s = np.sign(pw[m])
            print(f"{lo:>4}-{hi if hi < 1e9 else '':<5} pts/wk {m.sum():>7} {np.mean(s * real[m] > 0):>12.0%}"
                  f"{np.mean(s * pw[m]):>15.1f}{np.mean(s * real[m] / weeks[m]):>10.1f}")
    if rows[0].get("p_gain") is None:
        return
    p, y = np.array([r["p_gain"] for r in rows]), (real > 0).astype(float)
    print(f"\nchance the trade helps: Brier {np.mean((p - y) ** 2):.4f} (0.25 is a coin flip), "
          f"calibration slope {B._calibration_slope(p, y):.2f} (1 is calibrated)")
    for lo, hi, n, pm, ym in B._bins(p, y):
        print(f"  {lo:.0%}-{min(hi, 1):.0%}: {n:>6} sides, said {pm:.0%}, happened {ym:.0%}")
    sd = np.array([r["sd"] for r in rows])
    print(f"80% range held {np.mean(np.abs(real - pred) <= 1.2816 * sd):.0%} of the time, 50% range "
          f"{np.mean(np.abs(real - pred) <= 0.6745 * sd):.0%}")
    print("\nlabel                 sides   helped   projected/wk   real/wk")
    for g in dict.fromkeys(sorted((r["grade"] for r in rows), key=lambda g: -np.mean([r["p_gain"] for r in rows if r["grade"] == g]))):
        m = np.array([r["grade"] == g for r in rows])
        print(f"{g:<22}{m.sum():>5}{y[m].mean():>9.0%}{pw[m].mean():>14.1f}{(real[m] / weeks[m]).mean():>10.1f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--season", type=int, required=True)
    r.add_argument("--leagues", default="0")
    r.add_argument("--trades", type=int, default=TRADES)
    r.add_argument("--tag", default="", help="suffix of the projections file (backtest_sims prepare --tag)")
    r.add_argument("--inputs", type=Path, help="where the projections files are (default: data/cache/sims)")
    r.add_argument("--categories", nargs="?", const=",".join(NINE_CAT),
                   help="category leagues instead of points: nine, or your own with commas between them")
    r.add_argument("--out", type=Path, required=True)
    rep = sub.add_parser("report")
    rep.add_argument("paths", type=Path, nargs="+")
    args = ap.parse_args()
    if args.cmd == "report":
        report(load(args.paths))
        return
    if args.inputs:
        B.INPUTS = args.inputs
    season = B.load_season(args.season, args.tag)
    if args.categories:
        season.settings = season.settings.model_copy(update={
            "scoring": ScoringSettings(kind="categories", categories=args.categories.split(","))})
    args.out.mkdir(parents=True, exist_ok=True)
    for league in B._range(args.leagues):
        t = time.time()
        rows = run_league(season, league, args.trades)
        with gzip.open(args.out / f"{args.season}{args.tag}_{league}.json.gz", "wt", encoding="utf-8") as f:
            json.dump(rows, f)
        print(f"{args.season} league {league}: {len(rows)} sides, {time.time() - t:.0f}s", flush=True)


if __name__ == "__main__":
    main()
