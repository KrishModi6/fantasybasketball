"""Backtest of when an injured player comes back (fbb.projections.return_chances), on what ESPN said at the time.

ESPN keeps no old injury reports, but the Internet Archive has copies of its public injury page. Each copy gives a row
per listed player: his status, return date and note that day, his team's games from then on, and which of them he played.
The app's curve is scored on whether he plays each of his team's next games, against the rule before 7.4 (a fixed number
of games: the date, else the note, else four) and against the same curve fitted without the season it's scored on.

Before 2024 the page's date was the day of the news, not of the return, so earlier copies are left out.

  python -m scripts.backtest_sims prepare       # once: every week's projections (add --live for this season)
  python -m scripts.backtest_returns fetch      # once: the archived pages, slowly -> data/cache/injuries/
  python -m scripts.backtest_returns
"""

from __future__ import annotations

import argparse
import gzip
import html
import json
import math
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import fbb.projections as P  # noqa: E402
from fbb.history import CACHE_DIR  # noqa: E402
from fbb.xfp import EASTERN  # noqa: E402
from scripts.backtest_recency import season_logs  # noqa: E402
from scripts.backtest_sims import INPUTS  # noqa: E402

PAGES = CACHE_DIR / "injuries"
ARCHIVE = "https://web.archive.org"
PAGE = "https://www.espn.com/nba/injuries"
FIRST_COPY = date(2024, 1, 1)
COPIES = 80  # a season
MIN_MPG, MIN_LEFT, NEXT = 10.0, 5, 40
STATUS = {"Out": "OUT", "Day-To-Day": "DAY_TO_DAY"}
BANDS = ((0.0, 0.15), (0.15, 0.25), (0.25, 0.35), (0.35, 0.45), (0.45, 0.55), (0.55, 0.65), (0.65, 0.75), (0.75, 1.01))
TEAMS = dict(zip(
    "Atlanta Hawks|Boston Celtics|Brooklyn Nets|Charlotte Hornets|Chicago Bulls|Cleveland Cavaliers|Dallas Mavericks|"
    "Denver Nuggets|Detroit Pistons|Golden State Warriors|Houston Rockets|Indiana Pacers|LA Clippers|Los Angeles Lakers|"
    "Memphis Grizzlies|Miami Heat|Milwaukee Bucks|Minnesota Timberwolves|New Orleans Pelicans|New York Knicks|"
    "Oklahoma City Thunder|Orlando Magic|Philadelphia 76ers|Phoenix Suns|Portland Trail Blazers|Sacramento Kings|"
    "San Antonio Spurs|Toronto Raptors|Utah Jazz|Washington Wizards".split("|"),
    "ATL BOS BKN CHA CHI CLE DAL DEN DET GSW HOU IND LAC LAL MEM MIA MIL MIN NOP NYK OKC ORL PHI PHX POR SAC SAS TOR UTA "
    "WAS".split()))


# -- the archived pages ---------------------------------------------------------------------------

def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "research script", "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(request, timeout=60) as r:
        body = r.read()
    return gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body


def fetch(seasons: list[int]) -> None:
    """Up to COPIES copies a season, spread over it, one at a time with a pause."""
    PAGES.mkdir(parents=True, exist_ok=True)
    for s in seasons:
        first, last = max(date(s - 1, 10, 20), FIRST_COPY), date(s, 4, 15)
        query = urllib.parse.urlencode({"url": PAGE, "from": f"{first:%Y%m%d}", "to": f"{last:%Y%m%d}", "fl": "timestamp",
                                        "filter": "statuscode:200", "collapse": "timestamp:8"})
        copies = _get(f"{ARCHIVE}/cdx/search/cdx?{query}").decode().split()
        for stamp in copies[:: max(1, len(copies) // COPIES)]:
            path = PAGES / f"{stamp}.html"
            if path.exists():
                continue
            try:
                path.write_bytes(_get(f"{ARCHIVE}/web/{stamp}id_/{PAGE}"))
            except OSError as e:  # the archive turns fast readers away: run this again later for the rest
                print(f"  {stamp}: {e}", flush=True)
                time.sleep(20)
            time.sleep(2)
        print(f"{s - 1}-{s % 100}: {len(copies)} days with a copy", flush=True)


def _day(text: str, near: date, back: int) -> date | None:
    """A date the page gives without its year ("Dec 28"): the first one no more than ``back`` days before ``near``."""
    days = []
    for year in (near.year - 1, near.year, near.year + 1):
        try:
            days.append(datetime.strptime(f"{text} {year}", "%b %d %Y").date())
        except ValueError:  # no date, or Feb 29 of another year
            continue
    return min((d for d in days if d >= near - timedelta(days=back)), default=None)


def _cell(row: str, name: str) -> str:
    m = re.search(rf'<td class="col-{name}[^"]*">(.*?)</td>', row, re.S)
    return html.unescape(re.sub("<[^>]+>", "", m[1])).strip() if m else ""


def listings(page: str) -> list[tuple[str, str, str, str, str]]:
    """(team, player id, status, return date, note) for each player on a copy of the page."""
    out = []
    parts = re.split(r"injuries__teamName[^>]*>([^<]+)<", page)
    for name, body in zip(parts[1::2], parts[2::2]):
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
            who = re.search(r"/nba/player/_/id/(\d+)", row)
            if who:
                out.append((TEAMS.get(html.unescape(name).strip(), ""), who[1], *(_cell(row, c) for c in ("stat", "date", "desc"))))
    return out


def rows(seasons: list[int], folder: Path, tag: str) -> list[dict]:
    """One row per listed player and copy, for players the app projected for MIN_MPG or more that week."""
    pages = {path: datetime.strptime(path.stem[:14] + "+0000", "%Y%m%d%H%M%S%z").astimezone(EASTERN)
             for path in sorted(PAGES.glob("*.html"))}
    out = []
    for s in seasons:
        with gzip.open(folder / f"inputs_{s}{tag}.json.gz", "rt", encoding="utf-8") as f:
            inputs = json.load(f)
        opening, zero = date.fromisoformat(inputs["dates"][str(inputs["first"])]), inputs["first"]
        week_of = {d: mp for mp, days in inputs["matchup_periods"].items() for d in range(days[0], days[-1] + 1)}
        played: dict[str, dict[int, str]] = {}
        team_days: dict[str, set[int]] = {}
        for pid, games in season_logs(s).items():
            for g in games:
                if g["minutes"] > 0:
                    played.setdefault(pid, {})[g["period"]] = g["team"]
                    team_days.setdefault(g["team"], set()).add(g["period"])
        for path, seen in pages.items():
            now = seen.date()
            today = (now - opening).days + zero
            proj = inputs["proj"].get(str(week_of.get(today)), {})
            if now < FIRST_COPY or today < zero or not proj:
                continue
            start = today + (seen.hour >= 18)  # an evening copy: that night's games are under way
            for team, pid, status, when, note in listings(path.read_text(encoding="utf-8", errors="replace")):
                pr, mine = proj.get(pid), played.get(pid, {})
                days = sorted(team_days.get(team, ()))
                before, coming = [d for d in days if d < start], [d for d in days if d >= start]
                if status not in STATUS or not pr or pr["mpg"] < MIN_MPG or not before or len(coming) < MIN_LEFT:
                    continue
                if mine.get(min((d for d in mine if d >= start), default=0), team) != team:
                    continue  # traded before he played again
                # "Oct 1" stands for next season, however soon it is. Any other date can be up to two months old.
                back = _day(when, now, 0 if when == "Oct 1" else 60)
                told = re.match(r"(\w{3} \d+): (.*)", note, re.S)
                written = _day(told[1], now, 364) if told else None
                said = P.games_from_injury_note(told[2] if told else note, len(coming), (now - written).days if written else 0)
                date_games = -1  # none, or one that has passed
                if back and back >= now:
                    date_games = sum(opening + timedelta(days=d - zero) < back for d in coming)
                out.append({
                    "season": s, "pid": pid, "status": STATUS[status], "availability": pr["availability"],
                    "missed": next((k for k, d in enumerate(reversed(before)) if d in mine), len(before)),
                    "date_games": date_games, "note_games": said[0] if said else 0.0,
                    "played": np.array([d in mine for d in coming[:NEXT]], float),
                })
    return out


# -- the chance he plays each of the next games ---------------------------------------------------

def _sure(r: dict) -> int:
    """The games he's sure to miss, as the app reads the date and the note."""
    return max(r["date_games"], int(r["note_games"]) if r["status"] == "OUT" else 0, 0)


def fixed(r: dict) -> np.ndarray:
    """7.2.2: out until the date (one that takes in no game said he was back), else the note, else four games."""
    games = 0.5 if r["status"] != "OUT" else r["date_games"] if r["date_games"] >= 0 else max(4.0, r["note_games"])
    return r["availability"] * np.clip(np.arange(1, len(r["played"]) + 1) - games, 0, 1)


def curve(r: dict) -> np.ndarray:
    return r["availability"] * np.array(P.return_chances(r["status"], len(r["played"]), r["missed"], _sure(r)))


def refit(train: list[dict]) -> dict:
    """The curve's settings from these rows: a logistic in the game number, with later games counting less (they say
    less about the return)."""
    from scipy.optimize import minimize

    X, y, w, a = [], [], [], []
    for r in train:
        sure = _sure(r)
        k = np.arange(1, len(r["played"]) - sure + 1)
        if not len(k):
            continue
        one = r["status"] == "OUT" and r["missed"] == 1 and not sure
        X.append(np.stack([np.ones(len(k)), np.log(k), np.full(len(k), math.log1p(r["missed"])), one / k,
                           np.full(len(k), float(sure > 0))], 1))
        y.append(r["played"][sure:])
        w.append((k + sure) ** -0.5)
        a.append(np.full(len(k), r["availability"]))
    X, y, w, a = map(np.concatenate, (X, y, w, a))
    use = np.abs(X).sum(0) > 0

    def loss(b):
        p = np.clip(a / (1 + np.exp(-np.clip(X[:, use] @ b, -30, 30))), 1e-6, 1 - 1e-6)
        slope = (y / p - (1 - y) / (1 - p)) * p * (1 - p / a)
        return (-(w * (y * np.log(p) + (1 - y) * np.log(1 - p))).sum() / w.sum(),
                -(X[:, use] * (w * slope)[:, None]).sum(0) / w.sum())

    b = np.zeros(X.shape[1])
    b[use] = minimize(loss, np.zeros(use.sum()), jac=True, method="BFGS").x
    level, per_game, per_missed, one, dated = b.round(3).tolist()
    return {"BACK_LEVEL": (level, per_game, per_missed), "BACK_ONE_GAME": one, "BACK_DATED": dated}


def held_out(data: list[dict], status: str) -> list[np.ndarray]:
    """Each row's chances from the curve fitted on the other seasons."""
    saved = P.BACK_LEVEL, P.BACK_ONE_GAME, P.BACK_DATED
    out: dict[int, np.ndarray] = {}
    try:
        for s in sorted({r["season"] for r in data}):
            fit = refit([r for r in data if r["season"] != s])
            P.BACK_LEVEL = {**saved[0], status: fit["BACK_LEVEL"]}
            P.BACK_ONE_GAME, P.BACK_DATED = fit["BACK_ONE_GAME"], fit["BACK_DATED"]
            out.update({i: curve(r) for i, r in enumerate(data) if r["season"] == s})
    finally:
        P.BACK_LEVEL, P.BACK_ONE_GAME, P.BACK_DATED = saved
    return [out[i] for i in range(len(data))]


# -- the report -----------------------------------------------------------------------------------

def _said_and_played(chances: list[np.ndarray], data: list[dict]) -> str:
    said, did = np.concatenate(chances), np.concatenate([r["played"] for r in data])
    return "  ".join(f"{said[m].mean():.2f} -> {did[m].mean():.2f}" for lo, hi in BANDS
                     if (m := (said >= lo) & (said < hi)).sum() > 200)


def report(data: list[dict], status: str) -> None:
    data = [r for r in data if r["status"] == status]
    seasons = sorted({r["season"] for r in data})
    print(f"\n{status}: {len(data):,} listings of {len({(r['season'], r['pid']) for r in data}):,} player-seasons")
    print(f"  {'Brier score, game by game':32}" + "".join(f"{f'{s - 1}-{s % 100}':>9}" for s in seasons)
          + "   games expected less games played")
    tries = {"a fixed number of games": [fixed(r) for r in data], "the app's curve": [curve(r) for r in data],
             "the same curve, held out": held_out(data, status)}
    for n in (10, NEXT):
        print(f"  the next {n} games")
        for name, chances in tries.items():
            miss = [(p - r["played"])[:n] for p, r in zip(chances, data)]
            by = [np.mean(np.concatenate([m for m, r in zip(miss, data) if r["season"] == s]) ** 2) for s in seasons]
            print(f"    {name:30}" + "".join(f"{b:9.4f}" for b in by) + f"{np.mean([m.sum() for m in miss]):+12.2f}")
    print("  held out, said -> played: " + _said_and_played(tries["the same curve, held out"], data))
    print("  games missed so far: chance said -> share who played his team's next, third and tenth game")
    for dated in (False, True):
        for lo, hi in ((0, 0), (1, 1), (2, 3), (4, 9), (10, 19), (20, 99)):
            group = [(p[_sure(r):], r["played"][_sure(r):]) for p, r in zip(tries["the app's curve"], data)
                     if lo <= r["missed"] <= hi and bool(_sure(r)) == dated]
            if len(group) >= 100:
                at = [[(p[k - 1], y[k - 1]) for p, y in group if len(y) >= k] for k in (1, 3, 10)]
                print(f"    {'after the date or note' if dated else 'no date ahead':22} {lo}-{hi:<3} ({len(group):5,}): "
                      + "  ".join("{:.2f} -> {:.2f}".format(*np.mean(x, axis=0)) for x in at if x))
    print(f"  fitted on every season: {refit(data)}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", nargs="?", choices=("report", "fetch"), default="report")
    ap.add_argument("--inputs", type=Path, default=INPUTS, help="folder of backtest_sims' inputs")
    ap.add_argument("--tag", default="", help="which version of the inputs, as in backtest_sims prepare")
    args = ap.parse_args()
    if args.step == "fetch":
        return fetch([2024, 2025, 2026, 2027])
    seasons = [s for s in range(2024, 2040) if (args.inputs / f"inputs_{s}{args.tag}.json.gz").exists()]
    data = rows(seasons, args.inputs, args.tag)
    if not data:
        sys.exit("No archived pages, or no prepared seasons: see the top of scripts/backtest_returns.py.")
    for status in STATUS.values():
        report(data, status)


if __name__ == "__main__":
    main()
