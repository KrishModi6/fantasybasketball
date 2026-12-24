"""Attach recent season history, ages and debut years to snapshot players.

Live league feeds only carry the current and previous season, but the SPS
baseline and ML features want the last two completed seasons plus age. This
fills the gaps from the local history dataset and an on-disk bio cache, and
drops anything older, so a 2026-27 league works from 2024-25 onward.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import date
from pathlib import Path

from .baseline import first_season_used
from .history import CACHE_DIR, HISTORY_DIR, load_history
from .models import Player

log = logging.getLogger(__name__)
_BIO_LOCK = threading.Lock()
BIO_BUNDLED = HISTORY_DIR / "athletes.json"  # shipped with the training data
BIO_EXTRA = CACHE_DIR / "athletes_extra.json"  # players first seen at runtime


def _read(path: Path) -> dict[str, dict]:
    if path.exists():
        try:
            return json.loads(path.read_text())
        except json.JSONDecodeError:
            return {}
    return {}


def _season_now() -> int:
    """The app's id for the season in progress (2027 = 2026-27); a new one starts in August."""
    today = date.today()
    return today.year + (today.month >= 8)


def _load_bios() -> dict[str, dict]:
    return {**_read(BIO_BUNDLED), **_read(BIO_EXTRA)}


def fetch_missing_bios(player_ids: list[str], max_fetch: int = 120) -> int:
    """Fetch ages for players we have never seen (rookies, call-ups). Best effort."""
    from .connectors.espn import EspnClient

    with _BIO_LOCK:
        bios = _load_bios()
        # A download that failed is tried again the next day, after the players never asked about.
        today = date.today().isoformat()
        todo = sorted((pid for pid in player_ids if pid not in bios or (
            "error" in bios[pid] and bios[pid].get("tried") != today)), key=lambda pid: pid in bios)[:max_fetch]
        if not todo:
            return 0
        client = EspnClient(timeout=15)
        try:
            for pid in todo:
                try:
                    a = client.athlete(pid).get("athlete", {})
                    # "season" dates the age: ESPN gives it as of today, and enrich_players shifts it from there.
                    bios[pid] = {"age": a.get("age"), "debut_year": a.get("debutYear"), "season": _season_now()}
                except Exception as exc:  # noqa: BLE001 - a missing bio must never break a sync
                    bios[pid] = {"age": None, "debut_year": None, "error": str(exc)[:60], "tried": today}
        finally:
            client.close()
        extra = {**_read(BIO_EXTRA), **{pid: bios[pid] for pid in todo}}
        BIO_EXTRA.parent.mkdir(parents=True, exist_ok=True)
        BIO_EXTRA.write_text(json.dumps(extra))
        return len(todo)


def enrich_players(players: dict[str, Player], season: int) -> None:
    ds = load_history()
    bios = _load_bios()
    first = first_season_used(season)
    for pid, p in players.items():
        known = {h.season for h in p.history}
        extra = [h for h in ds.lines.get(pid, []) if first <= h.season < season and h.season not in known]
        played = [h.season for h in p.history if h.season < season]
        p.history = sorted((h for h in p.history + extra if h.season >= first), key=lambda h: h.season)
        bio = bios.get(pid) or {}
        if p.age is None and bio.get("age") is not None:
            # A bio records his age in one season (the bundled ones at the start of 2026-27, one fetched later in
            # the season it was fetched); shift to the projected season.
            p.age = float(bio["age"]) - (int(bio.get("season") or ds.age_season) - season)
        if p.debut_year is None and bio.get("debut_year"):
            p.debut_year = int(bio["debut_year"])
        # Before the trim above, a debut year or his older seasons still say how long he's been in the league.
        starts = played + [ds.first_season(pid, season) or season]
        if p.debut_year:
            starts.append(p.debut_year + 1)  # the calendar year he started: 2020 is 2020-21, season 2021 here
        p.first_season = min(starts)
