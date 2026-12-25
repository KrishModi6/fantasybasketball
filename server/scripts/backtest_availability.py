"""Backtest of who plays: a player's share of the games left (fbb.projections.season_availability), and a healthy
player's chance of playing each of his next games (MISS_NEXT_GAME in fbb.context).

2023-24 to 2025-26, each season projected by a model fitted on the seasons before it (scripts.backtest_recency).
At eight points of the season every player's share of his team's games left is projected from his preseason
estimate and his games so far, then compared with the share he really played. A player who is out at that point
counts from his return, since the app projects the length of an absence separately.

  python -m scripts.backtest_availability        # fits the preseason model of each season: a few minutes
"""

from __future__ import annotations

import argparse
import itertools
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import fbb.context as C  # noqa: E402
import fbb.projections as P  # noqa: E402
import scripts.backtest_recency as R  # noqa: E402

SEASONS = (2024, 2025, 2026)
CHECK_DAYS = (1, 7, 14, 28, 42, 56, 84, 112)
MIN_LEFT, NEXT = 10, 30
# (games the preseason estimate counts as, average player's share, distance kept before the season, and once it's on)
GRID = list(itertools.product((15, 30, 60, 90, 120, 180), (0.70, 0.73, 0.76, 0.80), (0.35, 0.5, 0.7, 1.0),
                              (0.0, 0.1, 0.2, 0.35)))


def cases(season: int) -> tuple[list, list, dict[int, list[bool]]]:
    """Player-checkpoints (season, preseason estimate, games played, team games, share left, games left, before
    opening night), healthy players' next games, and every absence: missed so far -> did he play the next game?"""
    logs = R.season_logs(season)
    pre = R.preseason(season, set(logs))
    team_days: dict[str, set[int]] = {}
    for games in logs.values():
        for g in games:
            team_days.setdefault(g["team"], set()).add(g["period"])
    share, nexts, absences = [], [], {}
    for pid, games in logs.items():
        if pid not in pre or not games:
            continue
        prior, mpg = float(pre[pid]["blend"]["avail"]), float(pre[pid]["blend"]["mpg"])
        played = {g["period"] for g in games}
        for day in CHECK_DAYS:
            seen = [g for g in games if g["period"] < day]
            days = sorted(team_days[(seen[-1] if seen else games[0])["team"]])
            past, left = [d for d in days if d < day], [d for d in days if d >= day]
            if past and past[-1] not in played:
                back = [d for d in left if d in played]
                left = [d for d in left if d > back[0]] if back else []
            elif seen and mpg >= 20 and len(left) >= NEXT:
                nexts.append([season, prior, sum(d in played for d in past), len(past)] + [d in played for d in left[:NEXT]])
            if len(left) >= MIN_LEFT:
                share.append([season, prior, sum(d in played for d in past), len(past),
                              sum(d in played for d in left) / len(left), len(left), day == 1])
        if mpg >= 20:
            ordered = sorted(games, key=lambda g: g["period"])
            for a, b in zip(ordered, ordered[1:] + [None]):
                if b and a["team"] != b["team"]:
                    continue
                gap = [d for d in team_days[a["team"]] if a["period"] < d and (b is None or d < b["period"])]
                for n in range(1, len(gap) + (b is not None)):  # after the last known miss nothing is known
                    absences.setdefault(n, []).append(n == len(gap))
    return share, nexts, absences


def availability(a: np.ndarray, games: float, base: float, start: float, late: float) -> np.ndarray:
    """fbb.projections.season_availability with other settings."""
    keep = late + (start - late) * np.exp(-a[:, 3] / P.AVAILABILITY_FADE_GAMES)
    return (games * (base + keep * (a[:, 1] - base)) + a[:, 2]) / (games + a[:, 3])


def next_games(avail: np.ndarray) -> np.ndarray:
    """A healthy player's chance of playing each of his next games, as AnalysisContext.p_play has it."""
    miss = 1 - avail[:, None]
    near = np.minimum(miss, C.MISS_NEXT_FLOOR + C.MISS_NEXT_GAME * miss)
    return 1 - (miss - (miss - near) * np.exp(-np.arange(NEXT) / C.MISS_RAMP_GAMES))


def report(share: np.ndarray, nexts: np.ndarray, absences: dict[int, list[bool]]) -> None:
    season, prior, real, left, opening = share[:, 0], share[:, 1], share[:, 4], share[:, 5], share[:, 6] == 1
    app = np.array([P.season_availability(p, n, int(g)) for _, p, n, g, *_ in share])

    def rmse(p: np.ndarray, m: np.ndarray) -> float:
        return math.sqrt(np.average((p[m] - real[m]) ** 2, weights=left[m]))

    every = {g: availability(share, *g) for g in GRID}
    print(f"share of the games left he plays, {len(share)} player-checkpoints (RMSE)\n"
          f"{'season':<10}{'preseason estimate':>20}{'the app':>10}{'fitted on the others':>22}{'before the season':>28}")
    for s in SEASONS:
        m, tr = season == s, season != s
        fit = min(GRID, key=lambda g: rmse(every[g], tr))
        print(f"{s - 1}-{s % 100:02d}   {rmse(prior, m):>20.3f}{rmse(app, m):>10.3f}{rmse(every[fit], m):>22.3f}"
              f"{rmse(prior, m & opening):>17.3f} -> {rmse(app, m & opening):.3f}   {fit}")
    print("\nsaid     sides   said   real")
    for lo, hi in ((0, 0.6), (0.6, 0.68), (0.68, 0.74), (0.74, 0.8), (0.8, 1.01)):
        m = (app >= lo) & (app < hi)
        if m.any():
            print(f"{lo:.0%}-{min(hi, 1):.0%} {m.sum():>7}"
                  f"{np.average(app[m], weights=left[m]):>7.0%}{np.average(real[m], weights=left[m]):>7.0%}")
    y = nexts[:, 4:]
    old, new = next_games(nexts[:, 1]), next_games(np.array([P.season_availability(p, n, int(g)) for p, n, g in nexts[:, 1:4]]))
    print(f"\nnext {NEXT} games of a healthy player with 20+ minutes, {len(y)} player-checkpoints (Brier)")
    for s in SEASONS:
        m = nexts[:, 0] == s
        print(f"{s - 1}-{s % 100:02d}: preseason estimate {np.mean((old[m] - y[m]) ** 2):.4f}, "
              f"the app {np.mean((new[m] - y[m]) ** 2):.4f}")
    print("game from now: " + ", ".join(f"{k + 1} said {new[:, k].mean():.2f} real {y[:, k].mean():.2f}" for k in (0, 2, 7, 29)))
    print("\nplays the next game after missing:")
    for lo, hi in ((1, 1), (2, 2), (3, 4), (5, 9), (10, 19), (20, 82)):
        got = [x for n, xs in absences.items() if lo <= n <= hi for x in xs]
        print(f"  {lo if lo == hi else f'{lo}-{hi}':>6} games: {np.mean(got):.2f}  (n={len(got)})")


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    with ProcessPoolExecutor(len(SEASONS)) as pool:
        parts = list(pool.map(cases, SEASONS))
    absences: dict[int, list[bool]] = {}
    for _, _, gaps in parts:
        for n, xs in gaps.items():
            absences.setdefault(n, []).extend(xs)
    report(np.array([r for p in parts for r in p[0]], float), np.array([r for p in parts for r in p[1]], float), absences)


if __name__ == "__main__":
    main()
