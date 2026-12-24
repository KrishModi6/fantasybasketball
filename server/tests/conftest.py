"""Shared fixtures."""

from __future__ import annotations

import os
import sys
import tempfile

import pytest

# Settings are read once and cached, so every test module shares this environment, set before any
# app import.
_tmp = tempfile.mkdtemp(prefix="fbb-test-")
os.environ.setdefault("FBB_SECRET_KEY", "test-secret-key-not-for-production-use-0123456789")
os.environ.setdefault("FBB_SCHEDULER_ENABLED", "false")
os.environ.setdefault("FBB_CRON_TOKEN", "test-cron-token")
os.environ.setdefault("FBB_CACHE_DIR", os.path.join(_tmp, "cache"))
os.environ.setdefault("FBB_TRACKING_URL", "")  # no published xFP file; tests that want one fake it
os.environ.setdefault("FBB_GAMES_URL", "")  # no published game predictions; tests that want them fake them
os.environ.setdefault("FBB_GAMES_SCORES_URL", "")  # and no live scores from ESPN

# FBB_TEST_POSTGRES=1 runs the API tests against a real (embedded) Postgres instead of SQLite.
# Needs `pip install -r requirements-dev.txt`. Must happen before the app is imported.
if os.environ.get("FBB_TEST_POSTGRES") == "1" and "FBB_DATABASE_URL" not in os.environ:
    import pgserver

    _pg = pgserver.get_server(tempfile.mkdtemp(prefix="fbb-pg-"), cleanup_mode="stop")
    os.environ["FBB_DATABASE_URL"] = _pg.get_uri()
os.environ.setdefault("FBB_DATABASE_URL", f"sqlite:///{_tmp}/test.db")

from factories import make_snapshot
from fbb.models import LeagueSnapshot


@pytest.fixture(autouse=True)
def no_optional_downloads(monkeypatch):
    """A refresh's extras (NBA.com shot tracking, ESPN player ages) stay off: tests that want them fake them, and
    waiting for the real ones took half a minute a refresh."""
    if sync := sys.modules.get("app.services.sync"):
        monkeypatch.setattr(sync, "fetch_missing_bios", lambda *a, **k: 0)
        monkeypatch.setattr(sync, "attach_tracking", lambda *a, **k: 0)


@pytest.fixture
def snapshot() -> LeagueSnapshot:
    return make_snapshot()
