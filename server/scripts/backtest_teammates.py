"""Backtest of the teammate factor (fbb.context.AnalysisContext.teammates): do players score more when
teammates sit, by as much as the app says, and most of all the ones who share their position?

Uses the out-of-sample weekly projections of scripts/backtest_sims.py (2023-24 to 2025-26: every week's
projections see only the games before it). Each game a player with a real role played is compared with his
projection for it, times the factor worked out from the teammates who really sat that day. That's what the app
knows once the injury report is out. The row "chances at the start of the week" uses only what it knew by then.

  python -m scripts.backtest_sims prepare        # once: projections and outcomes
  python -m scripts.backtest_teammates           # the three seasons side by side, about a minute
"""

from __future__ import annotations

import argparse
import itertools
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import fbb.context as C  # noqa: E402
import scripts.backtest_sims as B  # noqa: E402

MIN_MPG, MIN_FP = 10, 5
# What the factor would be with other settings: (boost, same spot, role power, role cap, cap).
APP = (C.TEAMMATE_BOOST, C.TEAMMATE_SAME_SPOT, C.TEAMMATE_ROLE_POWER, C.TEAMMATE_ROLE_CAP, C.TEAMMATE_CAP)
NO_POSITIONS = (0.45, 0.0, 1.0, 2.5, 0.35)  # the factor before 7.4
GRID = list(itertools.product((0.4, 0.5, 0.6, 0.7), (0.8, 1.0, 1.2, 1.5), (1.5, 2.0, 2.5, 3.0),
                              (3.5, 5.0, 8.0), (0.6, 1.0, 1.5)))
COLUMNS = ("season", "base", "week", "mpg", "sat", "sat_spot", "held", "held_spot", "real")


def rows(season: int, tag: str = "", inputs: Path | None = None) -> np.ndarray:
    """One row per game played (COLUMNS). The shares of his team's output that sat that day and that his projection
    already held, each also weighted by how much those teammates share his position."""
    if inputs:
        B.INPUTS = inputs
    s = B.load_season(season, tag)
    empty: dict[int, list[str]] = {t: [] for t in range(1, B.TEAMS + 1)}
    out = []
    for mp in sorted(s.proj):
        ctx = C.AnalysisContext(s.snapshot(mp, empty, {t: None for t in empty}, {t: [0, 0, 0] for t in empty}, [], {}),
                                s.proj[mp])
        for team, team_days in ctx.team_days.items():
            total = ctx._team_output(team)
            days = [d for d in s.mps[mp] if d in team_days]
            mates = [t for t in ctx._roster_of(team) if ctx.proj[t].fp_pg > 0]
            for pid in mates if total > 0 else ():
                pr = ctx.proj[pid]
                played = [d for d in days if d in s.actual.get(pid, {})]
                if pr.mpg < MIN_MPG or pr.fp_pg < MIN_FP or not played:
                    continue
                form = ctx.form(pid)
                factor, terms = ctx.teammates(pid), ctx._mate_terms.get(pid)
                share = np.array([ctx.proj[t].fp_pg / total * (t != pid) for t in terms.ids]) if terms else np.zeros(0)
                spot = C._overlap(C._spot(pr.positions), np.array([C._spot(ctx.proj[t].positions) for t in terms.ids])
                                  ) if terms else share
                for d in played:
                    sat = np.array([d not in s.actual.get(t, {}) for t in terms.ids]) * share if terms else share
                    # The part is his chance of sitting less what the projection holds, at the app's weights.
                    held = share * [1 - ctx.p_play(t).get(d, 0.0) for t in terms.ids] - terms.parts[
                        :, terms.days.index(d)] / (1 + C.TEAMMATE_SAME_SPOT / C.TEAMMATE_BOOST * spot) if terms else share
                    now = factor.get(d, 1.0)
                    out.append((season, pr.fp_pg * form.get(d, 1.0) / now, now, pr.mpg, sat.sum(), sat @ spot, held.sum(),
                                held @ spot, s.actual[pid][d]))
    return np.array(out)


def predict(a: np.ndarray, boost: float, same: float, power: float, role_cap: float, cap: float) -> np.ndarray:
    _, base, _, mpg, sat, sat_spot, held, held_spot, _ = a.T
    r = np.minimum(role_cap, (C.TEAMMATE_REF_MPG / mpg) ** power)
    f = (1 + r * (boost * sat + same * sat_spot)) / (1 + r * (boost * held + same * held_spot))
    return base * np.clip(f, 1 / (1 + cap), 1 + cap)


def rmse(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.sqrt(np.mean((p - y) ** 2)))


def report(a: np.ndarray) -> None:
    season, base, week, mpg, sat, sat_spot, held, held_spot, y = a.T
    seasons = sorted(set(season))
    preds = {"no factor": base, "chances at the start of the week": base * week,
             "who sat, no positions (before 7.4)": predict(a, *NO_POSITIONS), "who sat, the app": predict(a, *APP)}
    print(f"{len(a)} games played\n\nerror per game (RMSE, FP)" + " " * 17
          + "".join(f"{int(s) - 1}-{int(s) % 100:02d}  " for s in seasons) + "    all")
    for name, p in preds.items():
        print(f"  {name:<38}" + "".join(f"{rmse(p[season == s], y[season == s]):9.3f}" for s in seasons) + f"{rmse(p, y):9.3f}")
    errors = {g: (predict(a, *g) - y) ** 2 for g in GRID}
    fits = {s: min(GRID, key=lambda g: errors[g][season != s].mean()) for s in seasons}
    print(f"  {'fitted on the other two seasons':<38}" + "".join(
        f"{np.sqrt(errors[g][season == s].mean()):9.3f}" for s, g in fits.items()))
    for s, g in fits.items():
        print(f"    held out {int(s) - 1}-{int(s) % 100:02d}: boost, same spot, role power, role cap, cap = {g}")
    more, spot = sat - held, sat_spot - held_spot
    print("\nscored / projected" + " " * 26 + "games" + "".join(f"{n:>13}" for n in ("no factor", "no positions", "the app")))
    groups = {"everyone": np.ones(len(a), bool), "10-20% more of the team out than usual": (more >= 0.1) & (more < 0.2),
              "20-30% more out": (more >= 0.2) & (more < 0.3), "30% or more out": more >= 0.3,
              "10-20% more out at his position": (spot >= 0.1) & (spot < 0.2), "a teammate back (10% or more)": more <= -0.1}
    groups |= {f"10% or more out, {lo}-{hi} minutes": (more >= 0.1) & (mpg >= lo) & (mpg < hi)
               for lo, hi in ((10, 16), (16, 22), (22, 28), (28, 48))}
    for name, m in groups.items():
        print(f"  {name:<40}{m.sum():>7}" + "".join(
            f"{y[m].sum() / preds[n][m].sum():13.3f}"
            for n in ("no factor", "who sat, no positions (before 7.4)", "who sat, the app")))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, action="append", help="season(s), e.g. 2026 for 2025-26 (default: all three)")
    ap.add_argument("--tag", default="", help="suffix of the projections file (backtest_sims prepare)")
    ap.add_argument("--inputs", type=Path, help="where the projections files are (default: data/cache/sims)")
    args = ap.parse_args()
    seasons = args.season or list(B.SEASONS)
    with ProcessPoolExecutor(len(seasons)) as pool:
        report(np.concatenate(list(pool.map(rows, seasons, [args.tag] * len(seasons), [args.inputs] * len(seasons)))))


if __name__ == "__main__":
    main()
