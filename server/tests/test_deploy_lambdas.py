"""The automatic redeploy of the sims Lambdas: order, checks, and going back when something fails."""

import io
import json

import pytest

pytest.importorskip("boto3")
from scripts import deploy_lambdas as D  # noqa: E402

OLD = {D.SIMS: b"old sims", D.PREP: b"old prep"}
NEW = {D.SIMS: b"new sims", D.PREP: b"new prep"}


class Aws:
    """Both clients: S3 with versions, and Lambda functions that run whatever package they were pointed at."""

    class exceptions:
        class TooManyRequestsException(Exception):
            pass

    def __init__(self, bad=(), busy=0, espn_down=0):
        self.versions, self.code, self.log = [], dict(OLD), []
        self.bad, self.busy, self.espn_down, self.stuck = set(bad), busy, espn_down, set()

    def put_object(self, Bucket, Key, Body):
        self.versions.append(Body)
        return {"VersionId": str(len(self.versions) - 1)}

    def list_objects_v2(self, Bucket, Prefix):
        return {"Contents": [{"Key": Prefix + n} for n in ("2026.json.gz", "2027.json.gz", "2027_raw.json.gz")]}

    def get_function(self, FunctionName):
        return {"Code": {"Location": FunctionName}, "Configuration": self.get_function_configuration(FunctionName)}

    def get_function_configuration(self, FunctionName):
        return {"CodeSha256": D._sha(self.code[FunctionName])}

    def update_function_code(self, FunctionName, S3Bucket, S3Key, S3ObjectVersion):
        body = self.versions[int(S3ObjectVersion)]
        if body in self.stuck:
            raise ConnectionError("AWS is down")
        self.code[FunctionName] = body
        self.log.append(body.decode())

    def get_waiter(self, name):
        return type("W", (), {"wait": lambda self, **kw: None})()

    def invoke(self, FunctionName, Payload):
        if self.busy:
            self.busy -= 1
            raise self.exceptions.TooManyRequestsException
        event = json.loads(Payload)
        self.log.append(event)
        r = {}
        if FunctionName == D.PREP and self.espn_down:
            self.espn_down -= 1
            r, out = {"FunctionError": "Unhandled"}, {"errorMessage": "ESPN didn't answer"}
        elif self.code[FunctionName] in self.bad:
            r, out = {"FunctionError": "Unhandled"}, {"errorMessage": "KeyError: 'games_out'"}
        elif FunctionName == D.PREP:
            out = {"ok": True, "season": 2027, "weeks": 9}
        else:
            out = [{"result": "ok"}, {"result": "ok"}]
        return {**r, "Payload": io.BytesIO(json.dumps(out).encode())}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(D.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(D.time, "time", lambda: now[0])
    monkeypatch.setattr(D, "fetch", lambda name: OLD[name])


def _deploy(aws):
    D.deploy(aws, aws, "b", "canary-x", NEW)


def test_sims_go_first_and_each_function_is_tried_before_the_next():
    aws = Aws(busy=100, espn_down=1)  # a daily batch holds every slot, and ESPN drops one call
    _deploy(aws)
    assert aws.code == NEW
    selftest = {"action": "selftest"}
    assert aws.log == ["new sims", {"run": "canary-x", "tasks": [[2027, 0, 2], [2027, 1, 2]]}, "new prep",
                       selftest, selftest]


@pytest.mark.parametrize("broken", [b"new sims", b"new prep"])
def test_code_that_fails_its_check_is_taken_back(broken):
    aws = Aws(bad=[broken])
    with pytest.raises(RuntimeError, match="games_out"):
        _deploy(aws)
    assert aws.code == OLD


def test_one_function_that_cant_go_back_doesnt_keep_the_other_from_it(capsys):
    aws = Aws(bad=[b"new prep"])
    aws.stuck = {b"old prep"}
    with pytest.raises(RuntimeError, match="games_out"):  # what went wrong first, not the rollback's trouble
        _deploy(aws)
    assert aws.code == {D.SIMS: b"old sims", D.PREP: b"new prep"}
    assert "courtside-daily-prep did NOT get its old code back" in capsys.readouterr().err


def test_nothing_changes_when_there_is_no_way_back(monkeypatch):
    monkeypatch.setattr(D, "fetch", lambda name: b"half a download")
    aws = Aws()
    with pytest.raises(RuntimeError, match="nothing to go back to"):
        _deploy(aws)
    assert aws.log == [] and aws.versions == []
