"""Backtest of the power rankings: do teams go on to finish in the order they're ranked?

In the synthetic points leagues of scripts/backtest_sims.py it ranks the teams every week the way the app does
(league_strength), from what was known then, and compares each of the two rankings with how the teams' real scores do
against every other team's: over the next three weeks, and over the rest of the season. backtest_categories.py scores
the rankings of category leagues the same way.

  python -m scripts.backtest_sims prepare                             # once: projections and outcomes
  python -m scripts.backtest_rankings run --season 2026 --leagues 0-5 --out results/
  python -m scripts.backtest_rankings report results/
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
import time
from itertools import combinations
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import scripts.backtest_sims as B  # noqa: E402
from fbb.context import AnalysisContext  # noqa: E402
from fbb.strength import league_strength  # noqa: E402
from scripts.backtest_trades import load  # noqa: E402

RANKINGS = {"next": ("next three weeks", 3), "rest": ("rest of season", B.REG_WEEKS)}


def weeks_ranked() -> range:
    """The weeks worth ranking teams in: with results to go on, and three weeks left to be right about."""
    return range(2, B.REG_WEEKS - 1)


def ranked(ctx: AnalysisContext, records: dict[int, list[int]], windows=None) -> list[dict]:
    """Where the app has every team this week, and its win-loss record alone."""
    out = []
    for s in league_strength(ctx, windows, with_sim=False):
        w, l, d = records[s.team_id]
        out.append({"mp": ctx.s.current_matchup_period, "team": s.team_id, "next": s.power_score, "rest": s.ros_score,
                    "record": (w + d / 2) / max(w + l + d, 1)})
    return out


def run_league(season: B.Season, league: int, seen: B.Season | None = None) -> list[dict]:
    """One points league through its regular season. ``seen`` holds the projections the rankings come from, when they
    aren't the ones its managers go by."""
    seen = seen or season
    rng = np.random.default_rng([season.season, league])
    rosters = B.draft(season, rng)
    ir: dict[int, str | None] = {tid: None for tid in rosters}
    records = {tid: [0, 0, 0] for tid in rosters}
    schedule, results, scores = B.round_robin_schedule(), {}, {}
    weekly, ranks = [], []
    for mp in range(1, B.REG_WEEKS + 1):
        if mp > 1:
            B.manage(season, mp, rosters, ir, rng)
        if mp in weeks_ranked():
            snap = season.snapshot(mp, rosters, ir, records, schedule, results)
            for m in snap.matchups:
                if m.matchup_period < mp:
                    m.home_score, m.away_score = (scores[m.matchup_period][t] for t in (m.home_team_id, m.away_team_id))
            ranks += ranked(AnalysisContext(snap, seen.proj[mp]), records)
        real = scores[mp] = {tid: float(score) for tid, (score, _) in B.real_week(season, mp, rosters, ir).items()}
        weekly += [{"mp": mp, "a": a, "b": b, "y": (1 + float(np.sign(real[a] - real[b]))) / 2}
                   for a, b in combinations(rosters, 2)]
        for week, a, b in schedule:
            if week == mp:
                margin = real[a] - real[b]
                results[(mp, a)] = "HOME" if margin > 0 else "AWAY" if margin < 0 else "TIE"
                for tid, s in ((a, margin), (b, -margin)):
                    records[tid][0 if s > 0 else 1 if s < 0 else 2] += 1
    return [{"season": season.season, "league": league, "weekly": weekly, "ranks": ranks}]


# -- report -------------------------------------------------------------------------------------------

def in_order(league: dict, by: str, weeks: int) -> float:
    """The share of team pairs a ranking puts in the right order, going by how each does against every other team over
    the next ``weeks`` weeks. Pairs that end level don't count."""
    beat: dict[tuple[int, int], list[float]] = {}
    for r in league["weekly"]:
        beat.setdefault((r["mp"], r["a"]), []).append(r["y"])
        beat.setdefault((r["mp"], r["b"]), []).append(1 - r["y"])
    last, right = max(mp for mp, _ in beat), []
    for a, b in combinations(league["ranks"], 2):
        if a["mp"] == b["mp"]:
            real = sum(np.mean(beat[mp, a["team"]]) - np.mean(beat[mp, b["team"]])
                       for mp in range(a["mp"], min(a["mp"] + weeks, last + 1)))
            if abs(real) > 1e-9:
                right.append((1 + np.sign(round(a[by] - b[by], 12)) * np.sign(real)) / 2)
    return float(np.mean(right))


def report(leagues: list[dict]) -> None:
    print("team pairs in the right order   ranking   record alone")
    for by, (name, weeks) in RANKINGS.items():
        print(f"  {name:<30}{np.mean([in_order(lg, by, weeks) for lg in leagues]):>7.1%}"
              f"{np.mean([in_order(lg, 'record', weeks) for lg in leagues]):>15.1%}")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--season", type=int, required=True)
    r.add_argument("--leagues", default="0")
    r.add_argument("--tag", help="projections the rankings come from (backtest_sims prepare --tag); managers go by the plain ones")
    r.add_argument("--inputs", type=Path, help="where the projections files are (default: data/cache/sims)")
    r.add_argument("--out", type=Path, required=True)
    rep = sub.add_parser("report")
    rep.add_argument("paths", type=Path, nargs="+")
    args = ap.parse_args()
    if args.cmd == "report":
        leagues = load(args.paths)
        print(f"{len(leagues)} leagues, seasons {sorted({lg['season'] for lg in leagues})}\n")
        report(leagues)
        return
    if args.inputs:
        B.INPUTS = args.inputs
    season, seen = B.load_season(args.season), B.load_season(args.season, args.tag or "")
    args.out.mkdir(parents=True, exist_ok=True)
    for league in B._range(args.leagues):
        t = time.time()
        rows = run_league(season, league, seen)
        with gzip.open(args.out / f"{args.season}{args.tag or ''}_{league}.json.gz", "wt", encoding="utf-8") as f:
            json.dump(rows, f)
        print(f"{args.season} league {league}: {time.time() - t:.0f}s", flush=True)


if __name__ == "__main__":
    main()
