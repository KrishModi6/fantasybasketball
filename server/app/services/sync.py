"""Pull fresh data for a league and store it as a new snapshot."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, select, update

from fbb.connectors.base import ConnectorError, LeagueConnector
from fbb.connectors.demo import DemoConnector
from fbb.connectors.espn import EspnConnector
from fbb.connectors.fileimport import FileConnector
from fbb.connectors.flaim import FlaimConnector
from fbb.enrich import enrich_players, fetch_missing_bios
from fbb.xfp import attach_tracking
from fbb.models import LeagueSnapshot, ScoringSettings
from fbb.projections import ProjectionEngine
from fbb.schedule import GAME_LENGTH

from ..config import get_settings
from ..db import SessionLocal
from ..orm import Activity, League, LeagueMember, ProjectionHistory, Snapshot
from ..realtime import hub
from ..security import decrypt_json
from .analysis import invalidate, latest_snapshot_row, models, pack_snapshot, unpack_snapshot
from .board import MOVE_SOURCES, describe_move, refresh_board, roster_moves
from .odds import record_odds
from .ranks import record_ranks
from .rulings_share import pull_if_due

log = logging.getLogger(__name__)
KEEP_SNAPSHOTS = 20
# Raised when a sync starts collecting something older snapshots lack, so an updated app re-syncs those
# leagues when it starts instead of waiting for the hourly refresh. 1: xFP tracking (0.5.0 added it, but the
# snapshot an update found was the old one, so xFP, Luck and the projections built on them stayed missing).
# 2: expected assists, rebounds, steals, blocks and free throws calibrated to this season (fbb.xfp.calibrate_lines).
# 3: each team's tip-off (a finished game stops counting) and when each waiver claim clears.
# 4: each-category scoring, what a league uses that isn't modelled, the adds used this matchup and each injury note's date.
DATA_VERSION = 4
# After a refresh fails, the next automatic try comes 5 minutes later, then 10, 20 and 40, then at the league's
# usual interval. Most failures are a network blip or ESPN being busy, gone within minutes. Before, the next
# try waited for the regular schedule: up to an hour after a failed refresh from the app (or one cut off when
# Courtside closed), and every 10 minutes for good after a failed scheduled one, expired cookies included.
RETRY_FIRST = timedelta(minutes=5)
JUST_SYNCED = timedelta(minutes=1)  # a scheduled refresh skips a league refreshed this recently
INTERRUPTED = "The last refresh was cut off before it finished."
_failures: dict[str, tuple[int, datetime]] = {}  # league id -> (failed refreshes in a row, next automatic try)
# While a day's games are on, the engine refreshes this often itself, as the page does (LIVE_STALE_MS in
# web/src/lib/realtime.ts). Before, only an open page that was on screen did: with Courtside minimized or
# behind another window, scores and the odds chart waited for the hourly refresh in the middle of the games.
LIVE_INTERVAL = timedelta(minutes=3)
# One refresh in the last 15 minutes before a day's first tip-off, so the odds going into each day's games
# (Matchups, win chance by day) are saved fresh, with late scratches, and not up to an hour before.
BEFORE_TIP = timedelta(minutes=15)
_tips: dict[str, tuple[int, list[tuple[datetime, datetime]]]] = {}  # league id -> (snapshot id, each day's tip-offs)


def retry_at(league_id: str) -> datetime | None:
    """When a league whose last refresh failed is tried again automatically (None if not known here)."""
    failed = _failures.get(league_id)
    return failed[1] if failed else None


def _interval(league: League) -> timedelta:
    return timedelta(hours=league.sync_interval_hours or get_settings().sync_interval_hours)


def build_connector(league: League) -> LeagueConnector:
    cfg = decrypt_json(league.connector_config)
    if league.source == "espn":
        return EspnConnector(cfg["league_id"], league.season, cfg.get("espn_s2"), cfg.get("swid"))
    if league.source == "demo":
        return DemoConnector(season=league.season, team_count=int(cfg.get("team_count", 10)),
                             seed=int(cfg.get("seed", 7)), name=league.name)
    if league.source == "file":
        return FileConnector(cfg.get("spec", {}), league.season, league.name)
    if league.source == "flaim":
        return FlaimConnector(cfg["flaim_token"], cfg.get("platform", "espn"), cfg["league_id"], league.season,
                              league.name, url=get_settings().flaim_mcp_url)
    raise ConnectorError(f"Unknown source {league.source}")


def _keep_settings(db, league: League, snap: LeagueSnapshot) -> None:
    """Scoring and roster slots the owner edited here win over the ones the source sends (never ESPN's). Read again
    from the database, since they may have been edited while the refresh was downloading."""
    if league.source == "espn":
        return
    db.refresh(league, ["connector_config"])
    cfg = decrypt_json(league.connector_config)
    kept = (cfg.get("spec") if league.source == "file" else cfg.get("settings")) or {}
    if kept.get("scoring"):
        snap.settings.scoring = ScoringSettings.model_validate(kept["scoring"])
    if kept.get("roster_slots"):
        snap.settings.roster_slots = kept["roster_slots"]


def _log(db, league_id: str, kind: str, message: str, payload: dict | None = None) -> None:
    db.add(Activity(league_id=league_id, kind=kind, message=message, payload=payload or {}))


def _injury_changes(prev: LeagueSnapshot | None, new: LeagueSnapshot) -> list[tuple[str, str, str, str]]:
    if prev is None:
        return []
    out = []
    for pid in dict.fromkeys(e.player_id for t in new.teams for e in t.roster):
        a = prev.players.get(pid)
        b = new.players.get(pid)
        if a and b and (a.injury_status or "ACTIVE") != (b.injury_status or "ACTIVE"):
            out.append((pid, b.name, a.injury_status or "ACTIVE", b.injury_status or "ACTIVE"))
    return out


def run_sync(league_id: str, reason: str = "manual") -> None:
    """Fetch, store and post-process one league. Safe to call from a worker thread."""
    db = SessionLocal()
    try:
        league = db.get(League, league_id)
        if league is None:
            return
        if reason == "scheduled":
            # During games every league falls due at once, just as the open page asks for its own, and those
            # past the second wait their turn. One that a page refreshed meanwhile must not be fetched twice.
            done = league.last_synced_at
            if done is not None and done.tzinfo is None:
                done = done.replace(tzinfo=timezone.utc)
            if league.last_sync_status == "ok" and done and datetime.now(timezone.utc) - done < JUST_SYNCED:
                return
            claimed = db.execute(update(League).where(League.id == league_id, League.last_sync_status != "running")
                                 .values(last_sync_status="running")).rowcount
            db.commit()
            if not claimed:
                return
        else:  # the sync route has already marked it running
            league.last_sync_status = "running"
            db.commit()
        hub.publish(league_id, {"type": "sync_started", "reason": reason})
        try:
            snap = build_connector(league).fetch_snapshot()
        except ConnectorError as exc:
            _fail(db, league, str(exc), reason)
            return
        except Exception as exc:  # noqa: BLE001
            log.exception("sync failed for %s", league_id)
            _fail(db, league, f"Unexpected error while syncing: {exc}", reason)
            return

        try:
            _store(db, league, snap, reason)
        except Exception as exc:  # noqa: BLE001
            # Without this the league stayed "running", which every later refresh (scheduled or by hand)
            # skips, so it showed old data until the app was restarted.
            log.exception("sync failed after fetching %s", league_id)
            db.rollback()
            league = db.get(League, league_id)
            if league is not None:
                _fail(db, league, f"Unexpected error while saving the refresh: {exc}", reason)
    finally:
        db.close()


def _store(db, league: League, snap: LeagueSnapshot, reason: str) -> None:
    """Save a fetched snapshot and everything that follows from it: the feed, projection history, the board."""
    league_id = league.id
    prev_row = latest_snapshot_row(db, league_id)
    prev = unpack_snapshot(prev_row.data) if prev_row else None
    # Keep league-specific overrides of settings that the source can't express (file leagues).
    if league.name and snap.source in ("demo", "file"):
        snap.settings.name = league.name
    # Two optional downloads from different sites, side by side: waiting is nearly all they do.
    with ThreadPoolExecutor(max_workers=2) as pool:
        extras = {"player ages": pool.submit(fetch_missing_bios, list(snap.players), max_fetch=60),
                  "xFP tracking": pool.submit(attach_tracking, snap.players, snap.settings.season)}
    for what, job in extras.items():
        if job.exception() is not None:  # NBA.com, for one, does not answer cloud servers
            log.info("%s unavailable for %s: %s", what, league_id, job.exception())
    _keep_settings(db, league, snap)  # after the last download
    snap.data_version = DATA_VERSION
    db.add(Snapshot(league_id=league_id, source=snap.source, data=pack_snapshot(snap)))
    _prune(db, league_id)

    for pid, name, old, new in _injury_changes(prev, snap):
        _log(db, league_id, "injury", f"{name}: {old.replace('_', ' ').title()} → {new.replace('_', ' ').title()}",
             {"player_id": pid, "from": old, "to": new})
    said = set(prev.warnings) if prev else set()  # a file says the same at every refresh
    for w in [w for w in snap.warnings if w not in said][:20]:
        _log(db, league_id, "warning", w)
    moves = roster_moves(prev, snap) if league.source in MOVE_SOURCES else []
    for move in moves:
        _log(db, league_id, "transaction", describe_move(move, prev, snap), move)

    _record_projection_history(db, league_id, snap)
    claim_own_team(db, league, snap)
    league.season = snap.settings.season
    db.commit()
    invalidate(league_id)
    # Re-score the board before marking the refresh done, so anyone who sees the new sync time (by
    # push or by polling) also gets the new board. This also warms the analysis cache for page loads.
    try:
        refresh_board(db, league)
    except Exception:  # noqa: BLE001 - a stale board must never fail the refresh itself
        log.exception("board refresh failed for %s", league_id)
        db.rollback()
    # Saved before the refresh is marked done, so a page that reloads on the new sync time sees them.
    try:
        record_odds(db, league)
        db.commit()
    except Exception:  # noqa: BLE001 - a missed point on the odds chart must never fail the refresh
        log.exception("saving matchup odds failed for %s", league_id)
        db.rollback()
    try:
        record_ranks(db, league)
        db.commit()
    except Exception:  # noqa: BLE001 - nor must a missed ranking
        log.exception("saving power rankings failed for %s", league_id)
        db.rollback()
    league.last_synced_at = datetime.now(timezone.utc)
    league.last_sync_status = "ok"
    league.last_sync_error = None
    db.commit()
    _failures.pop(league_id, None)
    if moves:
        hub.publish(league_id, {"type": "roster_moves", "count": len(moves),
                                "first": describe_move(moves[0], prev, snap)})
    pull_if_due(db, league)  # the admin's latest rulings, for a desktop app with no page open that would ask
    hub.publish(league_id, {"type": "sync_completed", "reason": reason, "warnings": len(snap.warnings)})


def _swid(value: str | None) -> str:
    return (value or "").strip().strip("{}").upper()


def claimed_by_another(db, league_id: str, team_id: int, user_id: str) -> LeagueMember | None:
    """The other member who has the team, if one does. Holds the league's row until the caller commits, so two people
    claiming a team at the same moment can't both find it free."""
    db.execute(update(League).where(League.id == league_id).values(name=League.name),
               execution_options={"synchronize_session": False})
    return db.scalar(select(LeagueMember).where(LeagueMember.league_id == league_id, LeagueMember.team_id == team_id,
                                                LeagueMember.user_id != user_id)
                     .execution_options(populate_existing=True))


def claim_own_team(db, league: League, snap: LeagueSnapshot) -> None:
    """Give whoever connected an ESPN league the team ESPN says their login owns, if they have none yet.

    ESPN lists each team's owners by member id, which is the same GUID as the SWID cookie. Copies
    joined with an invite code are skipped: their cookies belong to whoever sent the code.
    """
    if league.source != "espn":
        return
    cfg = decrypt_json(league.connector_config)
    swid = _swid(cfg.get("swid"))
    if not swid or cfg.get("shared_by"):
        return
    creator = db.scalar(select(LeagueMember).where(LeagueMember.league_id == league.id,
                                                   LeagueMember.user_id == league.owner_id))
    if creator is None or creator.team_id is not None:
        return
    team = next((t for t in snap.teams if swid in {_swid(o) for o in t.owner_ids}), None)
    if team is None or claimed_by_another(db, league.id, team.id, league.owner_id):
        return
    db.refresh(creator)
    if creator.team_id is not None:  # they picked one themselves in the meantime
        return
    creator.team_id = team.id
    _log(db, league.id, "member", f"{team.name} was matched to the ESPN login that owns it", {"team_id": team.id})


def _fail(db, league: League, message: str, reason: str = "manual") -> None:
    count = _failures.get(league.id, (0, None))[0] + 1
    at = datetime.now(timezone.utc) + min(RETRY_FIRST * 2 ** min(count - 1, 8), _interval(league))
    _failures[league.id] = (count, at)
    league.last_sync_status = "error"
    league.last_sync_error = message[:1000]
    if count == 1:  # one line in the league feed for a run of failures, not one every few minutes
        _log(db, league.id, "sync_error", message[:480])
    db.commit()
    hub.publish(league.id, {"type": "sync_failed", "error": message, "reason": reason, "retry_at": at.isoformat()})


def _prune(db, league_id: str) -> None:
    ids = db.scalars(select(Snapshot.id).where(Snapshot.league_id == league_id)
                     .order_by(Snapshot.created_at.desc(), Snapshot.id.desc()).offset(KEEP_SNAPSHOTS)).all()
    if ids:
        db.execute(delete(Snapshot).where(Snapshot.id.in_(ids)))


def _record_projection_history(db, league_id: str, snap: LeagueSnapshot) -> None:
    """Upsert today's projection for every rostered + top free-agent player (time series for trend charts)."""
    enrich_players(snap.players, snap.settings.season)
    proj = ProjectionEngine(snap, models.get()).project_all()
    today = snap.schedule.period_dates.get(snap.current_period) or date.today()
    rostered = {e.player_id for t in snap.teams for e in t.roster}
    keep = rostered | {pid for pid, _ in sorted(((pid, -p.fp_pg) for pid, p in proj.items()),
                                                key=lambda x: x[1])[:250]}
    db.execute(delete(ProjectionHistory).where(ProjectionHistory.league_id == league_id,
                                               ProjectionHistory.as_of == today))
    for pid in keep:
        pr = proj.get(pid)
        if pr is None:
            continue
        db.add(ProjectionHistory(league_id=league_id, player_id=pid, as_of=today, fp_pg=round(pr.fp_pg, 3),
                                 mpg=round(pr.mpg, 2), availability=round(pr.availability, 3),
                                 games_out=round(pr.games_out, 1),
                                 injury_status=snap.players[pid].injury_status or "ACTIVE"))


def _game_times(db, league_id: str) -> list[tuple[datetime, datetime]]:
    """The first and last tip-off of every day of the league's season in its latest snapshot. Every day, not
    just the one the snapshot is on: a league refreshed once a day is still on yesterday when tonight's games
    start. Not the NBA's days after the league's last matchup (ESPN's season ends a week before the NBA's).
    Read once and kept until a newer snapshot arrives, because the scheduler asks every minute."""
    sid = db.scalar(select(Snapshot.id).where(Snapshot.league_id == league_id)
                    .order_by(Snapshot.created_at.desc(), Snapshot.id.desc()).limit(1))
    if sid is None:
        return []
    hit = _tips.get(league_id)
    if hit is not None and hit[0] == sid:
        return hit[1]
    try:
        snap = unpack_snapshot(db.get(Snapshot, sid).data)
        end = max((d for week in snap.settings.matchup_periods.values() for d in week), default=None)
        days = [tuple(t if t.tzinfo else t.replace(tzinfo=timezone.utc) for t in tips)
                for period, tips in snap.schedule.tipoffs.items() if end is None or period <= end]
    except Exception:  # noqa: BLE001 - one unreadable snapshot must not stop every league's refreshes
        log.exception("couldn't read the tip-off times of %s", league_id)
        days = []  # the league's usual interval still applies
    _tips[league_id] = (sid, days)
    return days


def _games_due(db, league: League, now: datetime, last: datetime) -> bool:
    """Due because of a day's games: every LIVE_INTERVAL while they're on, and once in the BEFORE_TIP
    minutes before the first tip-off. Only ESPN leagues have live scores to fetch."""
    if league.source != "espn":
        return False
    for first, latest in _game_times(db, league.id):
        if first <= now <= latest + GAME_LENGTH:
            return now - last >= LIVE_INTERVAL
        if first - BEFORE_TIP <= now < first:
            return last < first - BEFORE_TIP
    return False


def due_leagues(now: datetime | None = None, outdated: bool = False) -> list[str]:
    """Leagues to refresh: those whose sync interval has passed, those whose day's games are on or about to
    start (_games_due), those whose last refresh failed and whose retry time has come, and with ``outdated``
    (the first check after the app starts) those whose latest snapshot is older than DATA_VERSION or whose
    last refresh failed or was cut off before the app closed."""
    now = now or datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        out = []
        for lg in db.scalars(select(League)).all():
            if lg.last_sync_status == "running":
                continue
            failed = _failures.get(lg.id) if lg.last_sync_status == "error" else None
            if failed is not None:
                if now >= failed[1]:
                    out.append(lg.id)
                continue
            if outdated and lg.last_sync_status == "error":
                out.append(lg.id)
                continue
            interval = _interval(lg)
            last = lg.last_synced_at
            if last is not None and last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            if last is None or now - last >= interval:
                out.append(lg.id)
            elif _games_due(db, lg, now, last):
                out.append(lg.id)
            elif outdated:
                row = latest_snapshot_row(db, lg.id)
                if row is not None and unpack_snapshot(row.data).data_version < DATA_VERSION:
                    out.append(lg.id)
        return out
    finally:
        db.close()
