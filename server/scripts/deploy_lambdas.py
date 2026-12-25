"""Put this checkout's code on the two Lambda functions of the daily sims check, test it, and undo it if it fails
(docs/AWS.md, section 4, "After a release"). .github/workflows/update-sims.yml runs it for every release.

  1. Fetch the code both functions run now, to go back to.
  2. courtside-sims first: older sims code can't always read the inputs a newer courtside-daily-prep writes.
     Then two leagues are played on it, under a run name of their own.
  3. courtside-daily-prep, then its self-test: this season's projections from ESPN, with nothing saved.
  4. Start a small daily check, so every league played so far is scored on the new code. Nothing waits for it: if it
     can't run, the next scheduled one does the same.
If step 2 or 3 fails, both functions get their old code back and this exits with an error.

Usage: python -m scripts.deploy_lambdas [--profile courtside-sims-operator]
       --build <dir> only writes the packages there; --packages <dir> deploys ready-made ones, and then needs nothing
       but boto3 (the workflow does the two in separate jobs, so only the second can reach AWS)
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import boto3
from botocore.config import Config

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SIMS, PREP = "courtside-sims", "courtside-daily-prep"
ZIPS = {SIMS: "sims_lambda.zip", PREP: "daily_prep.zip"}  # in sims/code/ of the bucket
CHECK_LEAGUES = 64  # about 6 cents in week 9
BUSY_WAIT = 60 * 60  # a daily batch can hold all of the project's 10 Lambda slots for about 45 minutes


def build(out: Path) -> None:
    from scripts import daily_lambda, sims_lambda

    out.mkdir(parents=True, exist_ok=True)
    sims_lambda.build(out / ZIPS[SIMS])
    daily_lambda.build(out / ZIPS[PREP])


def _sha(body: bytes) -> str:
    return base64.b64encode(hashlib.sha256(body).digest()).decode()


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=300) as r:  # noqa: S310 - a signed https link from Lambda
        return r.read()


def running_code(lam, name: str) -> bytes:
    f = lam.get_function(FunctionName=name)
    body = fetch(f["Code"]["Location"])
    if _sha(body) != f["Configuration"]["CodeSha256"]:
        raise RuntimeError(f"Couldn't fetch the code {name} runs, so there would be nothing to go back to")
    return body


def put_code(lam, s3, bucket: str, name: str, body: bytes) -> None:
    """Upload a package, point the function at that exact upload, and check that it's what the function runs."""
    key = f"sims/code/{ZIPS[name]}"
    version = s3.put_object(Bucket=bucket, Key=key, Body=body)["VersionId"]
    lam.get_waiter("function_updated_v2").wait(FunctionName=name)  # one update at a time
    lam.update_function_code(FunctionName=name, S3Bucket=bucket, S3Key=key, S3ObjectVersion=version)
    lam.get_waiter("function_updated_v2").wait(FunctionName=name)
    if lam.get_function_configuration(FunctionName=name)["CodeSha256"] != _sha(body):
        raise RuntimeError(f"{name} doesn't run the package it was just given")
    print(f"{name}: now runs {_sha(body)[:8]} (S3 version {version})", flush=True)


def run(lam, name: str, event: dict):
    """Run a function and return its answer, waiting for a slot if a daily batch holds them all."""
    until = time.time() + BUSY_WAIT
    while True:
        try:
            r = lam.invoke(FunctionName=name, Payload=json.dumps(event))
            break
        except lam.exceptions.TooManyRequestsException:
            if time.time() > until:
                raise
            time.sleep(10)
    out = json.loads(r["Payload"].read())
    if r.get("FunctionError"):
        raise RuntimeError(f"{name} failed on the new code: {out}")
    return out


def try_sims(lam, s3, bucket: str, label: str) -> None:
    # The newest season with inputs: this one's appear when its first matchup week has ended.
    prefix = "sims/inputs/inputs_"
    names = [o["Key"][len(prefix):] for o in s3.list_objects_v2(Bucket=bucket, Prefix=prefix).get("Contents", [])]
    season = max(int(n[:4]) for n in names if n[4:] == ".json.gz")
    out = run(lam, SIMS, {"run": label, "tasks": [[season, 0, 2], [season, 1, 2]]})
    if [x["result"] for x in out] != ["ok", "ok"]:
        raise RuntimeError(f"{SIMS} couldn't play two leagues on the new code: {out}")
    print(f"{SIMS}: played two leagues of {season}", flush=True)


def try_prep(lam) -> None:
    try:
        out = run(lam, PREP, {"action": "selftest"})
    except RuntimeError as exc:  # ESPN has its moments
        print(f"{exc}\nTrying once more in a minute", flush=True)
        time.sleep(60)
        out = run(lam, PREP, {"action": "selftest"})
    if not out or not out.get("ok"):
        raise RuntimeError(f"{PREP} failed its self-test: {out}")
    print(f"{PREP}: rebuilt {out['season']}'s projections, {out['weeks']} finished weeks", flush=True)


def deploy(lam, s3, bucket: str, label: str, new: dict[str, bytes]) -> None:
    old = {name: running_code(lam, name) for name in (SIMS, PREP)}
    changed = []
    try:
        changed.append(SIMS)
        put_code(lam, s3, bucket, SIMS, new[SIMS])
        try_sims(lam, s3, bucket, label)
        changed.append(PREP)
        put_code(lam, s3, bucket, PREP, new[PREP])
        try_prep(lam)
    except BaseException as exc:
        print(f"Failed, so the old code goes back: {exc}", file=sys.stderr, flush=True)
        for name in reversed(changed):
            try:
                put_code(lam, s3, bucket, name, old[name])
            except Exception as again:  # noqa: BLE001 - the other function still has to go back
                print(f"{name} did NOT get its old code back: {again}", file=sys.stderr, flush=True)
        raise


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", help="default: the credentials in the environment")
    ap.add_argument("--region", default="us-east-2")
    ap.add_argument("--build", type=Path, metavar="DIR")
    ap.add_argument("--packages", type=Path, metavar="DIR")
    args = ap.parse_args()
    if args.build:
        build(args.build)
        return 0
    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    account = session.client("sts").get_caller_identity()["Account"]
    bucket = f"courtside-{account}-{args.region}-an"
    with tempfile.TemporaryDirectory() as tmp:
        if not args.packages:
            build(Path(tmp))
        new = {name: ((args.packages or Path(tmp)) / z).read_bytes() for name, z in ZIPS.items()}
    version = json.loads((ROOT.parent / "desktop" / "package.json").read_text(encoding="utf-8"))["version"]
    # No second tries by itself: leagues already played are skipped, so a repeated call would look like a failure.
    lam = session.client("lambda", config=Config(read_timeout=900, tcp_keepalive=True,
                                                 retries={"mode": "standard", "total_max_attempts": 1}))
    deploy(lam, session.client("s3"), bucket, f"canary-{version}-{int(time.time())}", new)
    print(f"Both functions run Courtside {version}", flush=True)
    try:
        lam.invoke(FunctionName=PREP, InvocationType="Event", Payload=json.dumps({"leagues": CHECK_LEAGUES}))
        print("Started a daily check, which scores every league played so far on the new code")
    except Exception as exc:  # noqa: BLE001 - the next scheduled run does the same
        print(f"Couldn't start a daily check now ({exc}); the next scheduled one scores them")
    return 0


if __name__ == "__main__":
    sys.exit(main())
