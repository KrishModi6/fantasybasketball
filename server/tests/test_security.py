"""Logins and saved ESPN connections survive an update of PyJWT and cryptography."""

from __future__ import annotations

import pytest

from app import security
from app.config import Settings

# Written by Courtside 7.4.0 (PyJWT 2.10.1, cryptography 46.0.3) with this made-up key.
OLD_KEY = "written-by-courtside-7.4.0-0123456789-abcdefghij"
OLD_TOKEN = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1c2VyLTEiLCJpYXQiOjE3OTgwNzA0MDAsImV4cCI6NDEwMjQ0NDgwMH0"
    ".XHNC50DPFvuOUTQEQiwPpHpJlJzQwkUS2TlOoIfH6v4"
)
OLD_CONNECTION = (
    b"gAAAAABrLcN3bXiuaXxo3Yc2WkY41zr-ZrD0Xqv2fqIe1bllA8lVXG0bGg3sendHdvSePD4avko6zo4zJbr2VuFOl-tglq6iLxPL"
    b"3zkipWkOOBDo-74EX3U5gALvhwyIHqjkWB0ts-GF"
)


@pytest.fixture(autouse=True)
def old_key(monkeypatch):
    monkeypatch.setattr(security, "get_settings", lambda: Settings(secret_key=OLD_KEY))


def test_old_login_token_still_opens():
    assert security.decode_token(OLD_TOKEN) == "user-1"


def test_old_saved_connection_still_opens():
    assert security.decrypt_json(OLD_CONNECTION) == {"espn_s2": "AEB%2F+x==", "swid": "{ABC-1}"}


def test_changed_token_and_connection_are_refused():
    head, _, signature = OLD_TOKEN.rpartition(".")
    assert security.decode_token(f"{head}.{'A' * len(signature)}") is None
    assert security.decrypt_json(b"A" * len(OLD_CONNECTION)) == {}
