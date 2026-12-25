"""Daily check of the matchup simulator against this season's finished weeks (docs/AWS.md, section 4).

Run at 7:30 AM and 6:30 PM US Eastern on AWS by the Lambda function courtside-daily-prep
(scripts/daily_lambda.py), or by hand from here:
  1. rebuild this season's projections week by week from ESPN's games so far, the way
     scripts/backtest_sims.py does for past seasons, and upload them to s3://<bucket>/sims/inputs/;
  2. score the pool of synthetic leagues already played through those weeks (win odds against who won,
     80% ranges against the real scores) into sims/daily/<season>/<day>.json and latest.json;
  3. add a new batch of leagues to the pool, sized so the runs spend about budget(day) of Lambda each.
     They run in the background, Lambda queueing what it can't run at once, and the next run scores them.
The pool belongs to the weeks finished and the engine's version (run daily-<season>-w<weeks>-<ENGINE>): every
run until the next week ends adds leagues the earlier ones didn't play, so the numbers get steadier through the
week. When a week ends a new pool starts, and its first FIRST_SLICE leagues are played and scored straight away.
Before the season's first matchup week ends there is nothing to score, and it stops after step 1.

Usage: python -m scripts.daily_sims [--season 2027] [--leagues 200] [--profile courtside]
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
import time
from datetime import date, datetime
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fbb.xfp import EASTERN, current_season  # noqa: E402
from scripts import backtest_sims as B  # noqa: E402
from scripts.push_tracking_s3 import BAD_CREDENTIALS, credentials_hint, default_bucket  # noqa: E402

FUNCTION = "courtside-sims"
# The last version that changed what the sims play or how they're scored. It's in the pool's name, so redeploying in
# the middle of a week starts a new pool instead of mixing two versions in one report.
ENGINE = "7.4"
# About $60 a month of Lambda at list price: 2 runs a day of 75,000 GB-seconds, $0.0000133334 per GB-second
# (37,500, about $30 a month, from 2026-11-14 to 2026-11-28; 25,000 for the first run, 6:30 PM on 2026-11-14).
BUDGET_GBS = 75_000
# From STEP_DOWN (US Eastern) runs go back to LATER_BUDGET_GBS, about $30 a month, so the project's credits
# last past 2027-03-31: on the free plan the project closes when they run out. $188.86 on 2026-11-28 leaves
# about $76 on Feb 1 and about $30 on Mar 31 (docs/AWS.md, section 4, Cost).
STEP_DOWN = date(2027, 2, 1)
LATER_BUDGET_GBS = 37_500
# What one league costs per finished week at the app's 10,000 draws: 3,008 MB times its share of an
# invocation's billed time. Measured on courtside-sims on 2026-11-14 with 2 leagues an invocation in week 3:
# 6.7 cold, 6.1 warm, so 6.5 (docs/AWS.md, section 4). 7.4 takes 9 to 16% longer a league on a PC, so 7.3 until it's
# measured there. Check it against real runs' REPORT lines now and then.
GBS_PER_LEAGUE_WEEK = 7.3
LEAGUES = 32  # the fewest a run adds
# The largest a pool grows. A week's pool holds about 14 runs' batches (about 160,000 league-weeks), so this
# only stops week 1's; the report reads 11,530 leagues of week 5 in under a minute with about 200 MB.
MAX_LEAGUES = 100_000
FIRST_SLICE = 64  # a new pool's leagues played and scored before the run's report
PER_INVOCATION = 2  # one process per league: 3,008 MB of Lambda is about 1.7 vCPUs
WAIT = 13 * 60  # seconds to wait for a new pool's first slice; an invocation stops at 15 minutes


def budget(day: date) -> int:
    """The GB-seconds a run on ``day`` (US Eastern) may spend."""
    return BUDGET_GBS if day < STEP_DOWN else LATER_BUDGET_GBS


def batch(weeks: int, gbs: int = BUDGET_GBS) -> int:
    """How many leagues a run adds, so a run costs about ``gbs`` whatever the week."""
    return max(LEAGUES, int(gbs / (GBS_PER_LEAGUE_WEEK * max(weeks, 1))))


def _played(s3, bucket: str, run: str) -> set[int]:
    """The leagues of a pool with results, from their file names (<season>_<league>_g<group>.json.gz)."""
    out = set()
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"sims/results/{run}/"):
        out.update(int(o["Key"].rsplit("/", 1)[1].split("_")[1]) for o in page.get("Contents", []))
    return out


def _send(lam, run: str, season: int, leagues: range) -> None:
    for i in range(leagues.start, leagues.stop, PER_INVOCATION):
        tasks = [[season, lg, B.APP_GROUP] for lg in range(i, min(i + PER_INVOCATION, leagues.stop))]
        lam.invoke(FunctionName=FUNCTION, InvocationType="Event", Payload=json.dumps({"run": run, "tasks": tasks}))


def _report(lam, run: str, season: int, day: str) -> dict:
    resp = lam.invoke(FunctionName=FUNCTION, Payload=json.dumps({"run": run, "action": "report", "season": season, "day": day}))
    out = json.loads(resp["Payload"].read())
    if resp.get("FunctionError"):
        raise RuntimeError(f"Report failed: {out}")
    print(f"  {out['leagues']} leagues, weeks 1-{out['weeks']}, {out['matchups']} matchups: Brier {out['brier']:.3f}, "
          f"log loss {out['logloss']:.3f}, 80% ranges held {out['range80']:.0%}, scores {out['bias_pct']:+.1%} vs "
          f"projected; sims/daily/{season}/latest.json", flush=True)
    return out


def check(session: boto3.Session, bucket: str, season: int, leagues: int | None = None,
          deadline: float | None = None) -> dict | None:
    """Steps 1-3: the report's headline numbers, or None before the season's first week has ended.
    ``leagues`` overrides how many a run adds; ``deadline`` (time.time()) stops the wait for a new pool's first slice."""
    path = B.prepare(season, live=True)
    if path is None:
        print(f"Season {season}: no matchup week has finished yet; nothing to check")
        return None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        weeks = int(json.load(f)["weeks"])
    today = datetime.now(EASTERN).date()
    day = today.isoformat()
    run = f"daily-{season}-w{weeks}-{ENGINE}"
    s3 = session.client("s3")
    # Retries with backoff when Lambda is busy: the project runs at most 10 functions at once.
    lam = session.client("lambda", config=Config(read_timeout=900, retries={"mode": "standard", "max_attempts": 10}))
    s3.upload_file(str(path), bucket, f"sims/inputs/{path.name}")
    played = _played(s3, bucket, run)
    start = max(played, default=-1) + 1
    todo = range(start, min(start + (leagues or batch(weeks, budget(today))), MAX_LEAGUES))
    if not played:  # a new pool: play its first leagues now, so this run has numbers to report
        first, todo = range(todo.start, min(todo.start + FIRST_SLICE, todo.stop)), range(min(todo.start + FIRST_SLICE, todo.stop), todo.stop)
        _send(lam, run, season, first)
        print(f"s3://{bucket}: new pool {run}, first {len(first)} leagues sent to Lambda", flush=True)
        deadline = deadline or time.time() + WAIT
        while len(_played(s3, bucket, run)) < len(first):
            if time.time() > deadline:
                raise RuntimeError(f"Only {len(_played(s3, bucket, run))} of {len(first)} leagues finished in time; "
                                   f"see CloudWatch log group /aws/lambda/{FUNCTION}")
            time.sleep(15)
    out = _report(lam, run, season, day)  # before the batch, so it never waits behind it for a Lambda slot
    _send(lam, run, season, todo)
    print(f"  {len(todo)} more leagues (from {todo.start}) sent to Lambda; the next run scores them", flush=True)
    return {**out, "added": len(todo)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default=os.environ.get("AWS_PROFILE", "courtside"))
    ap.add_argument("--region", default="us-east-2")
    ap.add_argument("--bucket", default=os.environ.get("FBB_S3_BUCKET"),
                    help="defaults to courtside-<account id>-<region>-an")
    ap.add_argument("--season", type=int, default=current_season())
    ap.add_argument("--leagues", type=int, help="how many leagues to add (default: what the budget allows)")
    args = ap.parse_args()

    try:
        session = boto3.Session(profile_name=args.profile, region_name=args.region)
        bucket = args.bucket or default_bucket(session)  # checks the sign-in before ESPN is asked
        check(session, bucket, args.season, args.leagues)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (BotoCoreError, ClientError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        if isinstance(exc, BotoCoreError) or exc.response.get("Error", {}).get("Code") in BAD_CREDENTIALS:
            print(credentials_hint(args.profile), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
