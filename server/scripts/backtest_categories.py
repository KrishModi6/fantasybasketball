"""Backtest of category leagues: are the odds of winning a week, the playoffs and the title right, and the rankings?

The synthetic leagues, out-of-sample weekly projections and real daily lineups of scripts/backtest_sims.py, with every
week decided by categories (nine by default). It asks the app's own code for

  * the odds between every two teams each week (MatchupModel, the quick odds), overall and by category
  * the simulator's odds of a win and a tie in the week's matchups (MatchupSimulator, what the Matchups page shows)
  * playoff and title odds at seven points of the season (simulate_season)
  * both power rankings each week (backtest_rankings.py)

and scores them against what the real box scores give. The standings are kept both ways ESPN offers: one win a week for
the most categories, and a win, loss or tie for every category.

  python -m scripts.backtest_sims prepare                             # once: projections and outcomes
  python -m scripts.backtest_categories run --season 2026 --leagues 0-5 --out results/
      # eight categories: --categories "PTS,REB,AST,STL,BLK,3PM,FG%,FT%"
  python -m scripts.backtest_categories report results/

What it can't show: teams are drafted and run by expected fantasy points, not with categories in mind. Every pair of
teams is scored each week, so the pairs aren't independent, and a season's leagues share the same real games.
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
from fbb.boxscore import STATS, CategoryScale  # noqa: E402
from fbb.context import AnalysisContext  # noqa: E402
from fbb.matchup_sim import MatchupSimulator  # noqa: E402
from fbb.models import ScoringSettings  # noqa: E402
from fbb.rosters import season_windows  # noqa: E402
from fbb.strength import MatchupModel, normal_cdf_all, simulate_season  # noqa: E402
from scripts import backtest_rankings as R  # noqa: E402
from scripts.backtest_trades import NINE_CAT, load  # noqa: E402

KINDS = {"most": False, "each": True}  # how a week counts in the standings -> ScoringSettings.each_category


def category_odds(mm: MatchupModel, a: int, b: int, mp: int) -> np.ndarray:
    """a's chance of winning each category of a week against b, a tie as half."""
    gap, cov = mm._category_gap(a, b, mp)
    sd, step = np.sqrt(np.maximum(np.diag(cov), 1e-12)), mm._step()
    return (normal_cdf_all((gap - step) / sd) + 1 - normal_cdf_all((-gap - step) / sd)) / 2


def real_categories(season: B.Season, mp: int, rosters: dict, ir: dict, scale: CategoryScale, box: dict) -> tuple[dict, dict]:
    """Every team's real week: its categories (higher is better), and its fantasy points, which settle ties for the
    playoffs. ``box``: every player's real box scores by day."""
    boxes = {tid: total + np.zeros(len(STATS)) for tid, (total, _) in B.real_week(season, mp, rosters, ir, box).items()}
    points = ScoringSettings()
    return ({tid: scale.values(box)[0] * scale.sign for tid, box in boxes.items()},
            {tid: points.fantasy_points(dict(zip(STATS, map(float, box)))) for tid, box in boxes.items()})


def seeds(records: dict, beat: np.ndarray | None, points: dict) -> list[int]:
    """The playoff field, best first: win percentage, then the record among the tied teams (when weeks are won or
    lost as a whole), then points."""
    pct = {t: (w + 0.5 * d) / max(w + l + d, 1) for t, (w, l, d) in records.items()}

    def among(t: int) -> float:
        tied = [o for o in pct if o != t and abs(pct[o] - pct[t]) < 1e-9]
        met = sum(beat[t, o] + beat[o, t] for o in tied) if beat is not None else 0
        return sum(beat[t, o] for o in tied) / met if met else 0.5

    return sorted(pct, key=lambda t: (-pct[t], -among(t), -points[t]))[:B.PLAYOFF_TEAMS]


def run_league(season: B.Season, league: int, seen: B.Season | None = None, cats: list[str] = NINE_CAT) -> list[dict]:
    """One league through a whole season. ``seen`` holds the projections the odds come from, when they aren't the ones
    its managers go by."""
    seen, scale = seen or season, CategoryScale(cats)
    rng = np.random.default_rng([season.season, league])
    rosters = B.draft(season, rng)
    ir: dict[int, str | None] = {tid: None for tid in rosters}
    records = {kind: {tid: [0, 0, 0] for tid in rosters} for kind in KINDS}
    points = {tid: 0.0 for tid in rosters}
    beat = np.zeros((B.TEAMS + 1, B.TEAMS + 1))
    schedule, results = B.round_robin_schedule(), {}
    settings = {kind: season.settings.model_copy(update={"scoring": ScoringSettings(
        kind="categories", categories=cats, each_category=each)}) for kind, each in KINDS.items()}
    weekly, odds, ranks = [], [], []

    def context(kind: str, mp: int) -> AnalysisContext:
        snap = season.snapshot(mp, rosters, ir, records[kind], schedule, results)
        return AnalysisContext(snap.model_copy(update={"settings": settings[kind]}), seen.proj[mp])

    for mp in range(1, B.REG_WEEKS + 1):
        if mp > 1:
            B.manage(season, mp, rosters, ir, rng)
        ctx = context("most", mp)
        days = ctx.matchup_days(mp)
        mm = MatchupModel(ctx, {t: ctx.project_window(ctx.team_roster(t), days, team_id=t) for t in rosters})
        real, scored = real_categories(season, mp, rosters, ir, scale, seen.box)
        games = [(a, b) for m, a, b in schedule if m == mp]
        for a, b in combinations(rosters, 2):
            won = np.sign(np.round(real[a] - real[b], 9))
            row = {"mp": mp, "a": a, "b": b, "p": mm.p_win(a, b, mp), "y": (1 + float(np.sign(won.sum()))) / 2,
                   "cat_p": [round(float(p), 4) for p in category_odds(mm, a, b, mp)], "cat_y": [(1 + float(w)) / 2 for w in won]}
            if (a, b) in games or (b, a) in games:
                sim = MatchupSimulator(ctx, seed=hash((season.season, league, mp, a)) % 2**32).simulate(a, b, mp, n=B.N_SIMS)
                row.update(sim=sim["teams"][0]["win_prob"] + sim["tie_prob"] / 2, tie=sim["tie_prob"])
            weekly.append(row)
        rest = season_windows(ctx)  # the same players do the same things however a week counts
        if mp in R.weeks_ranked():
            ranks += R.ranked(ctx, records["most"], rest)
        if mp in B.CHECKPOINTS:
            for kind in KINDS:
                c = context(kind, mp)
                table = simulate_season(c, MatchupModel(c, rest), n=B.N_SEASON_SIMS,
                                        seed=hash((season.season, league, mp)) % 2**32)
                odds += [{"kind": kind, "mp": mp, "team": tid, "playoff": r["playoff_odds"], "title": r["title_odds"],
                          "wins": r["proj_wins"] + r["proj_ties"] / 2} for tid, r in table.items()]
        for a, b in games:
            won = np.sign(np.round(real[a] - real[b], 9))
            margin = int(won.sum())
            results[(mp, a)] = "HOME" if margin > 0 else "AWAY" if margin < 0 else "TIE"
            for tid, other, s in ((a, b, 1), (b, a, -1)):
                records["most"][tid][0 if s * margin > 0 else 1 if margin else 2] += 1
                beat[tid, other] += 1.0 if s * margin > 0 else 0.0 if margin else 0.5
                for i, n in enumerate(((won == s).sum(), (won == -s).sum(), (won == 0).sum())):
                    records["each"][tid][i] += int(n)
        for tid, p in scored.items():
            points[tid] += p

    # Playoffs: 1 against 4 and 2 against 3, then the final, by real categories. A tie goes to the better seed.
    field = {kind: seeds(records[kind], beat if kind == "most" else None, points) for kind in KINDS}
    alive = {kind: [(s[0], s[3]), (s[1], s[2])] for kind, s in field.items()}
    for mp in (B.REG_WEEKS + 1, B.REG_WEEKS + 2):
        B.manage(season, mp, rosters, ir, rng)
        real, _ = real_categories(season, mp, rosters, ir, scale, seen.box)
        for kind, pairs in alive.items():
            through = []
            for a, b in pairs:
                a, b = sorted((a, b), key=field[kind].index)
                through.append(a if np.sign(np.round(real[a] - real[b], 9)).sum() >= 0 else b)
            alive[kind] = [tuple(through)]
    for row in odds:
        w, _, d = records[row["kind"]][row["team"]]
        row.update(made=float(row["team"] in field[row["kind"]]), won=float(row["team"] == alive[row["kind"]][0][0]),
                   real_wins=w + d / 2)
    return [{"season": season.season, "league": league, "categories": cats, "weekly": weekly, "odds": odds, "ranks": ranks}]


# -- report -------------------------------------------------------------------------------------------

def scores(p, y) -> dict[str, float]:
    """How good a set of odds was. ``y`` is 1 for a win, 0 for a loss and 0.5 for a tie."""
    p, y = np.clip(np.array(p, float), 1e-4, 1 - 1e-4), np.array(y, float)
    clear = y != 0.5
    return {"n": len(p), "log_loss": float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))),
            "brier": float(np.mean((p - y) ** 2)), "slope": B._calibration_slope(p, y),
            "right": float(np.mean((p[clear] > 0.5) == (y[clear] > 0.5)))}


def report(leagues: list[dict]) -> None:
    line = "{:<28}{n:>7}{log_loss:>10.4f}{brier:>9.4f}{slope:>8.2f}{right:>8.0%}".format
    weekly = [r for lg in leagues for r in lg["weekly"]]
    print(f"{len(leagues)} leagues, seasons {sorted({lg['season'] for lg in leagues})}")
    print(f"\n{'weekly odds':<28}{'n':>7}{'log loss':>10}{'Brier':>9}{'slope':>8}{'right':>8}")
    print(line("every two teams", **scores([r["p"] for r in weekly], [r["y"] for r in weekly])))
    played = [r for r in weekly if "sim" in r]
    for name, key in (("matchups, quick odds", "p"), ("matchups, simulator", "sim")):
        print(line(name, **scores([r[key] for r in played], [r["y"] for r in played])))
    print(f"  ties: the simulator said {np.mean([r['tie'] for r in played]):.1%}, "
          f"happened {np.mean([r['y'] == 0.5 for r in played]):.1%}")
    for i, cat in enumerate(leagues[0]["categories"]):
        print(line(f"  {cat}", **scores([r["cat_p"][i] for r in weekly], [r["cat_y"][i] for r in weekly])))
    print("\nsaid, and happened")
    for lo, hi, n, said, was in B._bins(np.array([r["p"] for r in weekly]), np.array([r["y"] for r in weekly])):
        print(f"  {lo:.0%}-{min(hi, 1):.0%}: {n:>6} pairs, said {said:.0%}, happened {was:.0%}")
    odds = [r for lg in leagues for r in lg["odds"]]
    print(f"\n{'season odds':<28}{'n':>7}{'log loss':>10}{'Brier':>9}{'slope':>8}{'right':>8}")
    for kind in KINDS:
        rows = [r for r in odds if r["kind"] == kind]
        for name, p, y in (("playoffs", "playoff", "made"), ("title", "title", "won")):
            print(line(f"{name}, {kind} categories", **scores([r[p] for r in rows], [r[y] for r in rows])))
        gap = np.array([r["wins"] - r["real_wins"] for r in rows])
        print(f"  wins: off by {np.sqrt((gap ** 2).mean()):.1f} (RMSE), {gap.mean():+.2f} on average")
    print()
    R.report(leagues)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--season", type=int, required=True)
    r.add_argument("--leagues", default="0")
    r.add_argument("--tag", help="projections the odds come from (backtest_sims prepare --tag); managers go by the plain ones")
    r.add_argument("--inputs", type=Path, help="where the projections files are (default: data/cache/sims)")
    r.add_argument("--categories", default=",".join(NINE_CAT), help="the league's categories, with commas between them")
    r.add_argument("--out", type=Path, required=True)
    rep = sub.add_parser("report")
    rep.add_argument("paths", type=Path, nargs="+")
    args = ap.parse_args()
    if args.cmd == "report":
        report(load(args.paths))
        return
    if args.inputs:
        B.INPUTS = args.inputs
    season, seen = B.load_season(args.season), B.load_season(args.season, args.tag or "")
    args.out.mkdir(parents=True, exist_ok=True)
    for league in B._range(args.leagues):
        t = time.time()
        rows = run_league(season, league, seen, args.categories.split(","))
        with gzip.open(args.out / f"{args.season}{args.tag or ''}_{league}.json.gz", "wt", encoding="utf-8") as f:
            json.dump(rows, f)
        print(f"{args.season} league {league}: {len(rows[0]['weekly'])} pairs of teams, {time.time() - t:.0f}s", flush=True)


if __name__ == "__main__":
    main()
