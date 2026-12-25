"""The automatic redeploy of the sims Lambdas: order, checks, and going back when something fails."""

import io
import json
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("boto3")
from scripts import deploy_lambdas as D  # noqa: E402

SEASON = 2027
LATEST = f"sims/daily/{SEASON}/latest.json"
HEADLINE = {"leagues": 66, "weeks": 9, "brier": 0.2, "range80": 0.82, "bias_pct": -0.01}


class Aws:
    """Both clients: S3 with versions, and Lambda functions that run whatever package they were pointed at."""

    class exceptions:
        class TooManyRequestsException(Exception):
            pass

    def __init__(self, old, bad=(), busy=0, scored=True):
        self.versions, self.when, self.code, self.log = {}, {}, {}, []
        self.clock = datetime(2026, 12, 25, tzinfo=timezone.utc)
        self.bad, self.busy = set(bad), busy
        for name, body in old.items():
            self.put_object("b", D.KEYS[name], body)
            self.code[name] = body
        self.put_object("b", f"sims/inputs/inputs_{SEASON}.json.gz", b"x")
        if scored:
            self.put_object("b", LATEST, json.dumps({"headline": HEADLINE}).encode())

    def put_object(self, Bucket, Key, Body):
        self.versions.setdefault(Key, []).append(Body)
        self.clock += timedelta(seconds=1)
        self.when[Key] = self.clock
        return {"VersionId": str(len(self.versions[Key]) - 1)}

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.versions[Key][-1])}

    def list_objects_v2(self, Bucket, Prefix):
        return {"Contents": [{"Key": k, "LastModified": t} for k, t in self.when.items() if k.startswith(Prefix)]}

    def get_function_configuration(self, FunctionName):
        return {"CodeSha256": D._sha(self.code[FunctionName])}

    def update_function_code(self, FunctionName, S3Bucket, S3Key, S3ObjectVersion):
        self.code[FunctionName] = self.versions[S3Key][int(S3ObjectVersion)]
        self.log.append((FunctionName, self.code[FunctionName]))

    def get_waiter(self, name):
        return type("W", (), {"wait": lambda self, **kw: None})()

    def invoke(self, FunctionName, Payload, InvocationType="RequestResponse"):
        if self.busy:
            self.busy -= 1
            raise self.exceptions.TooManyRequestsException
        ok = self.code[FunctionName] not in self.bad
        self.log.append(("run", FunctionName, json.loads(Payload)))
        if FunctionName == D.PREP:
            if ok:
                self.put_object("b", LATEST, json.dumps({"headline": HEADLINE}).encode())
            return {"StatusCode": 202}
        out = [{"result": "ok" if ok else "KeyError: 'games_out'"}] * 2
        return {"Payload": io.BytesIO(json.dumps(out).encode())}


OLD = {D.SIMS: b"old sims", D.PREP: b"old prep"}
NEW = {D.SIMS: b"new sims", D.PREP: b"new prep"}


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(D.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(D.time, "time", lambda: now[0])


def _deploy(aws):
    D.deploy(aws, aws, "b", SEASON, "canary-x", NEW)


def test_sims_go_first_and_each_function_is_tried_before_the_next():
    aws = Aws(OLD, busy=3)  # a daily batch holds every slot for a while
    _deploy(aws)
    assert aws.code == NEW
    assert [e[1] if e[0] == "run" else e for e in aws.log] == [
        (D.SIMS, b"new sims"), D.SIMS, (D.PREP, b"new prep"), D.PREP]


@pytest.mark.parametrize("broken", [b"new sims", b"new prep"])
def test_code_that_fails_its_check_is_taken_back(broken):
    aws = Aws(OLD, bad=[broken])
    with pytest.raises(RuntimeError):
        _deploy(aws)
    assert aws.code == OLD
    # The newest upload is again what each function runs, so the next redeploy can go back to it too.
    assert {name: aws.versions[key][-1] for name, key in D.KEYS.items()} == OLD


def test_nothing_changes_when_there_is_no_way_back():
    aws = Aws(OLD)
    aws.code[D.PREP] = b"deployed by hand"
    with pytest.raises(RuntimeError, match="nothing was changed"):
        _deploy(aws)
    assert aws.log == []


def test_before_the_first_scored_week_there_is_no_report_to_wait_for():
    aws = Aws(OLD, bad=[b"new prep"], scored=False)
    del aws.when[f"sims/inputs/inputs_{SEASON}.json.gz"]
    _deploy(aws)
    assert aws.code == NEW
    assert aws.log[1][2]["tasks"] == [[SEASON - 1, 0, 2], [SEASON - 1, 1, 2]]
