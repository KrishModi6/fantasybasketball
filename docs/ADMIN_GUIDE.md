# Admin guide

## Architecture

```
  Browser / PWA ─┐                   ┌─ ESPN fantasy API (league, players, schedule)
  Electron app ──┼─ HTTPS + WSS ─► FastAPI ─┼─ ESPN site API (injuries, news, bios)
                 │                   │      └─ Flaim MCP (optional)
                 │                   ├─ SQLite / Postgres (users, leagues, snapshots, history)
                 │                   ├─ Analysis cache (per league + snapshot + overrides)
                 │                   └─ Scheduler (refresh every N hours, optional weekly retrain)
```

- **One code base, three clients.** The React app in `web/` is the website, the PWA and, wrapped by Electron in `desktop/`, the desktop app.
- **Snapshots.** Every sync stores a compressed `LeagueSnapshot` (the last 20 are kept) plus a daily per-player projection row (`projection_history`). Together they form the time series used for trend lines and injury-change alerts.
- **Analysis.** Projections and rest-of-season lineup simulations take 1–2 s per league. They're cached in memory and rebuilt only when a new snapshot arrives or an override changes.

## Configuration

Environment variables (prefix `FBB_`), or a `server/.env` file. See `server/.env.example`.

| Variable | Default | Purpose |
|---|---|---|
| `FBB_DATABASE_URL` | `sqlite:///server/data/app.db` | Any SQLAlchemy URL, e.g. `postgresql+psycopg://user:pw@host/db` |
| `FBB_SECRET_KEY` | auto-generated into `data/secret.key` | Signs sessions and encrypts stored ESPN cookies. **Set it in production and keep it stable**; changing it signs everyone out and makes stored cookies unreadable |
| `FBB_PUBLIC_URL` | `http://localhost:5173` | Used to build invite links |
| `FBB_CORS_ORIGINS` | localhost + `app://fbb` | Comma-separated allowed browser origins. Keep `app://fbb` for the desktop app |
| `FBB_SYNC_INTERVAL_HOURS` | `1` | Default refresh cadence for new leagues; owners can change it per league. Open apps also refresh data older than 30 minutes |
| `FBB_SCHEDULER_ENABLED` | `true` | Background refresh loop |
| `FBB_MIN_MANUAL_SYNC_MINUTES` | `5` | Members' manual refresh cooldown |
| `FBB_RETRAIN_ENABLED` / `FBB_RETRAIN_INTERVAL_DAYS` | `false` / `7` | Periodic history refresh + retrain (hot-reloaded) |
| `FBB_FLAIM_MCP_URL` | `https://api.flaim.app/mcp` | Flaim endpoint |
| `FBB_WEB_DIST` | `../web/dist` | If present, the API also serves the built website (single origin) |

## Deploying

**Single container (recommended).** The Dockerfile builds the web app and serves it from the API on port 8000:
```bash
docker build -t courtside .
docker run -d -p 8000:8000 \
  -e FBB_SECRET_KEY="$(openssl rand -base64 48)" \
  -e FBB_PUBLIC_URL=https://courtside.example.com \
  -e FBB_CORS_ORIGINS=https://courtside.example.com,app://fbb \
  -v courtside-db:/app/server/data/db \
  courtside
```
Put it behind HTTPS (Caddy, nginx, or your host's TLS). WebSockets must be proxied (`Upgrade` headers).

**Postgres.** Set `FBB_DATABASE_URL`; the driver is already in `server/requirements.txt`. Tables are created on startup. For schema changes beyond additive ones, introduce Alembic.

**Desktop builds.**
- Windows: `npm run dist:win` (in `desktop/`).
  - On a machine without Developer Mode, electron-builder may fail to unpack its signing tools (a symlink privilege error). Enable Developer Mode, or pre-extract `winCodeSign` into `%LOCALAPPDATA%\electron-builder\Cache\winCodeSign\winCodeSign-2.6.0`.
  - Code signing: see [Signing the Windows app](DEVELOPMENT.md#signing-the-windows-app).
- macOS: `npm run dist:mac` on a Mac. Notarisation needs an Apple Developer ID (`APPLE_ID`, `APPLE_APP_SPECIFIC_PASSWORD`, `APPLE_TEAM_ID`).
- Point users' desktop apps at your server: the sign-in screen has a server address field, or set `COURTSIDE_SERVER` at build time.

## Operations

- **Health:** `GET /api/health`.
- **Sync failures:**
  - visible to owners under League → Data and sync, and in the league feed;
  - expired ESPN cookies show as "ESPN refused access" or "non-JSON response": the owner pastes fresh cookies;
  - a crash mid-sync is reset to an error state on restart.
- **ESPN rate limits:** requests are spaced ≥0.35 s. One that can't connect, times out or gets a 429/5xx is tried 5 times over about 30 seconds (at most 90 seconds in all). The scheduler runs at most 2 league syncs in parallel and checks every minute for due leagues.
- **Failed refreshes:** a league whose refresh failed is tried again 5 minutes later, then after 10, 20 and 40 minutes, then at its usual interval (`sync.RETRY_FIRST`). The league feed gets one `sync_error` line per run of failures. A refresh cut off when the engine stopped is tried again on the first check after it starts. The retry times live in memory, so with several server processes a league one of them saw fail waits for its usual interval in the others.
- **Backups:** back up the database (SQLite: copy `app.db` while the app is idle, or use `sqlite3 .backup`) and `FBB_SECRET_KEY`. The model and history in `server/data/` can be regenerated from the scripts.
- **Retraining by hand:** `python -m scripts.build_history && python -m scripts.fetch_game_logs && python -m scripts.train_model`. Check the printed backtest; the new model is picked up automatically.

### Trade rulings

A league's admin can rule each trade fair or not fair from the **Admin** tab. A ruling lives in its own table (`trade_rulings`), never changes a trade's evaluation, and can't touch ESPN, which Courtside only reads. It keeps a copy of Courtside's numbers from the admin's app. If projection overrides went into them, the copy is flagged `adjusted` and everyone reading the ruling is told, since overrides in one desktop app aren't visible in another.

- **Who the admin is.** The owner of a copy of the league, unless it was joined with an invite code (`shared_by` or `joined_with_code` in its connector config) and has no admin code (`admin_key`), or the Worker has said someone else holds the league (`admin_elsewhere`). `GET /api/leagues/{id}` reports it as `me.is_admin`, and the routes refuse everyone else with `403`.
- **On a shared server** every member reads the same database, so nothing else is involved.
- **In the desktop app** each copy has its own database, so ESPN leagues send rulings through the same Cloudflare Worker as the AI assistant (`/v1/leagues/{league_key}/rulings`, in `cloudflare/ai-proxy/`). `league_key` is a hash of the ESPN league id and season, so the Worker doesn't learn which league it is. The admin's copy sends; every other copy reads them into its own table at most once a minute, on opening the board or dashboard and after each refresh.
- **Proving who's the admin.** The client token in release builds identifies the app, not a person. So the admin's copy makes a random key (saved encrypted in `user_settings`, kept when an AI key is removed) and sends it as `X-League-Admin`. The first ruling for a league claims it, the Worker keeps only the key's SHA-256 in `league_admins`, and later writes without the key get `403`.
- **Ask the real admin to make a first ruling soon after updating.** Until someone claims the league, anyone who connected it by hand could. If the wrong copy claims it, or the admin loses their database, reset the claim:
  ```bash
  npx wrangler@4 d1 execute courtside-ai --remote --command "DELETE FROM league_admins WHERE league = '<league_key>'"
  ```
  `<league_key>` is the first 40 hex characters of the SHA-256 of `courtside:espn:<league id>:<season>`. The next ruling sent claims the league again, and existing rulings stay in `league_rulings` until replaced.
- **Admin codes.** A copy that joined with an invite code can't claim a league, so if the real admin's copy came from one, or they've moved computer, lock the league to a code they enter under **League admin** on the League tab. Make a long random code, then store only its SHA-256 as the league's `key_hash`:
  ```bash
  npx wrangler@4 d1 execute courtside-ai --remote --command "INSERT INTO league_admins(league, key_hash, claimed_at) VALUES ('<league_key>', '<sha256 of the code>', <now in ms>) ON CONFLICT(league) DO UPDATE SET key_hash = excluded.key_hash, claimed_at = excluded.claimed_at"
  ```
  The app checks a code by asking the Worker whether it holds the league, and keeps it encrypted with that league (`admin_key`), apart from the key it makes for itself. An unclaimed league has no right code, so lock the league first. The code covers one season, since `league_key` includes it: each new season's first ruling claims that season's league under the same code.
- **Deploying.** Apply the tables, then deploy, before the app release that uses them. A copy that reaches an older Worker keeps its rulings pending and sends them later, so the order can't lose any. From `cloudflare/ai-proxy/`:
  ```bash
  npm run schema
  ```
  ```bash
  npm run deploy
  ```
- **Limits.** 16 KB a ruling, 500 a league, and `RULINGS_DAILY_LIMIT` writes a day across all leagues (`wrangler.toml`).

### League votes

Every member can vote fair or not fair on the trades that went through: real trades a refresh found, and board posts that have since happened (`trade_polls`, `trade_votes`; `services/votes.py`). Ideas can't be voted on. Like a ruling, a vote never changes a trade's evaluation and can't touch ESPN.

- **On a shared server** each member's vote is a row, and the count is those rows.
- **In the desktop app**, ESPN leagues send votes through the Worker (`/v1/leagues/{league_key}/votes`, tables `league_polls` and `league_votes`). Any copy can write. Each makes a random voter key (in `user_settings`), sent as `X-League-Voter`; the Worker keeps its SHA-256, one vote per key and trade, and answers with the trade and the count. A vote is saved only once the Worker has it, so a copy that can't reach the Worker (or reaches one deployed before votes existed) gets `503` and saves nothing. Every copy finds the same real trades in its own refreshes, so the Worker only has to carry the count. 0.6.1 could also open polls on analyzed trades; newer copies ignore any poll that isn't a trade they saw go through.
- **Deploying.** The same two commands as above, schema first, before the app release that has votes.
- **Limits.** 300 polls a league, 60 voters a poll, and the same `RULINGS_DAILY_LIMIT` on writes. The client token is in every release build, so someone who extracts it could add votes; the limits cap that, and a poll's rows can be removed in D1 (`DELETE FROM league_votes WHERE league = ? AND trade_key = ?`).

## Scaling

- The API is stateless except for the in-memory analysis cache and the WebSocket hub.
- To run several instances:
  1. Use Postgres.
  2. Replace `realtime.Hub.publish` with Redis pub/sub so every instance relays events to its own sockets.
  3. Run the scheduler in exactly one instance (`FBB_SCHEDULER_ENABLED=false` elsewhere).
- Each league's analysis takes ~50–100 MB in memory. `CACHE_SIZE` in `app/services/analysis.py` bounds it.

## Security notes

- Passwords: bcrypt (12 rounds) over a SHA-256 pre-hash, so long passphrases aren't truncated.
- Sessions: HS256 JWTs.
- ESPN cookies and Flaim tokens are Fernet-encrypted at rest and never returned by the API.
- League data is visible only to members. Non-members get `404`, so league IDs can't be probed.
- Invite codes are 8 characters from a 32-symbol alphabet (~10¹² combinations), expire (30 days by default), and can be revoked or use-limited.
- Uploads are capped at 8 MB and parsed as data only.
- The desktop app runs with context isolation, sandboxing and no Node integration. It serves only its bundled files and opens external links in the system browser.
