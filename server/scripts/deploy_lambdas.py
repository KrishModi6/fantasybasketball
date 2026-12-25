"""Put this checkout's code on the two Lambda functions of the daily sims check, test it, and undo it if it fails
(docs/AWS.md, section 4, "After a release"). .github/workflows/update-sims.yml runs it for every release.

  1. Build both packages, and download the two the functions run now, to go back to.
  2. courtside-sims first: older sims code can't always read the inputs a newer courtside-daily-prep writes.
     Then two leagues are played on it, under a run name of their own.
  3. courtside-daily-prep, then one real daily check with a small batch. It scores every league played so far on the
     new code and adds a few; the scheduled runs go on from there with full batches.
If a step fails, both functions get their old packages back and this exits with an error.

Usage: python -m scripts.deploy_lambdas [--profile courtside-sims-operator]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path

import boto3
from botocore.config import Config

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fbb.xfp import current_season  # noqa: E402
from scripts import daily_lambda, sims_lambda  # noqa: E402
from scripts.push_tracking_s3 import default_bucket  # noqa: E402

SIMS, PREP = "courtside-sims", "courtside-daily-prep"
KEYS = {SIMS: "sims/code/sims_lambda.zip", PREP: "sims/code/daily_prep.zip"}
BUILD = {SIMS: sims_lambda.build, PREP: daily_lambda.build}
CHECK_LEAGUES = 64  # what the daily check after a redeploy adds: about 6 cents in week 9
BUSY_WAIT = 25 * 60  # a daily batch can hold all of the project's 10 Lambda slots; one frees up every minute or two
REPORT_WAIT = 40 * 60  # the check itself has 15 minutes, and may have to wait for a slot too


def _sha(body: bytes) -> str:
    return base64.b64encode(hashlib.sha256(body).digest()).decode()


def running(lam, name: str) -> str:
    return lam.get_function_configuration(FunctionName=name)["CodeSha256"]


def put_code(lam, s3, bucket: str, name: str, body: bytes) -> None:
    """Upload a package, point the function at that exact upload, and check that it's what the function runs."""
    version = s3.put_object(Bucket=bucket, Key=KEYS[name], Body=body)["VersionId"]
    lam.update_function_code(FunctionName=name, S3Bucket=bucket, S3Key=KEYS[name], S3ObjectVersion=version)
    lam.get_waiter("function_updated").wait(FunctionName=name)
    if running(lam, name) != _sha(body):
        raise RuntimeError(f"{name} doesn't run the package it was just given")
    print(f"{name}: now runs {_sha(body)[:8]} (S3 version {version})", flush=True)


def _newest(s3, bucket: str, key: str):
    """When ``key`` was last written, or None if it doesn't exist."""
    found = s3.list_objects_v2(Bucket=bucket, Prefix=key).get("Contents", [])
    return next((o["LastModified"] for o in found if o["Key"] == key), None)


def play_two(lam, s3, bucket: str, season: int, run: str) -> None:
    if _newest(s3, bucket, f"sims/inputs/inputs_{season}.json.gz") is None:
        season -= 1  # nothing to play before this season's first week has ended
    event = json.dumps({"run": run, "tasks": [[season, 0, 2], [season, 1, 2]]})
    until = time.time() + BUSY_WAIT
    while True:
        try:
            r = lam.invoke(FunctionName=SIMS, Payload=event)
            break
        except lam.exceptions.TooManyRequestsException:
            if time.time() > until:
                raise
            time.sleep(15)
    out = json.loads(r["Payload"].read())
    if r.get("FunctionError") or [x["result"] for x in out] != ["ok", "ok"]:
        raise RuntimeError(f"{SIMS} couldn't play two leagues on the new code: {out}")
    print(f"{SIMS}: played two leagues of {season} on the new code", flush=True)


def daily_check(lam, s3, bucket: str, season: int) -> None:
    latest = f"sims/daily/{season}/latest.json"
    before = _newest(s3, bucket, latest)
    # Started in the background: GitHub's network drops a connection that is silent for a few minutes.
    lam.invoke(FunctionName=PREP, InvocationType="Event", Payload=json.dumps({"leagues": CHECK_LEAGUES}))
    if before is None:
        print(f"{PREP}: started; no matchup week of {season} has been scored yet, so there's no report to wait for")
        return
    until = time.time() + REPORT_WAIT
    while (_newest(s3, bucket, latest) or before) <= before:
        if time.time() > until:
            raise RuntimeError(f"{PREP} wrote no report in {REPORT_WAIT // 60} minutes; see CloudWatch log group "
                               f"/aws/lambda/{PREP}")
        time.sleep(15)
    h = json.loads(s3.get_object(Bucket=bucket, Key=latest)["Body"].read())["headline"]
    print(f"{PREP}: {h['leagues']} leagues, weeks 1-{h['weeks']}: Brier {h['brier']:.3f}, 80% ranges held "
          f"{h['range80']:.0%}, scores {h['bias_pct']:+.1%} vs projected", flush=True)


def deploy(lam, s3, bucket: str, season: int, run: str, new: dict[str, bytes]) -> None:
    old = {name: s3.get_object(Bucket=bucket, Key=key)["Body"].read() for name, key in KEYS.items()}
    for name, body in old.items():
        if running(lam, name) != _sha(body):  # deployed some other way: there would be nothing to go back to
            raise RuntimeError(f"{name} doesn't run the newest package at {KEYS[name]}; nothing was changed")
    changed = []
    try:
        for name in (SIMS, PREP):
            changed.append(name)
            put_code(lam, s3, bucket, name, new[name])
            if name == SIMS:
                play_two(lam, s3, bucket, season, run)
            else:
                daily_check(lam, s3, bucket, season)
    except BaseException:
        print("Failed, so the old code goes back", file=sys.stderr, flush=True)
        for name in reversed(changed):
            put_code(lam, s3, bucket, name, old[name])
        raise


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", help="default: the credentials in the environment")
    ap.add_argument("--region", default="us-east-2")
    args = ap.parse_args()
    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    bucket = default_bucket(session)  # before the build, so a missing sign-in shows at once
    with tempfile.TemporaryDirectory() as tmp:
        new = {}
        for name, build in BUILD.items():
            path = Path(tmp) / f"{name}.zip"
            build(path)
            new[name] = path.read_bytes()
    version = json.loads((ROOT.parent / "desktop" / "package.json").read_text(encoding="utf-8"))["version"]
    lam = session.client("lambda", config=Config(read_timeout=900, retries={"mode": "standard", "max_attempts": 3}))
    deploy(lam, session.client("s3"), bucket, current_season(), f"canary-{version}-{int(time.time())}", new)
    print(f"Both functions run Courtside {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
