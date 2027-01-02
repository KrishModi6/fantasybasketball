# server/app: the API

The FastAPI server around the engine: logins, leagues, refreshing from ESPN, trade rulings, votes and the assistant.
Paths are from this folder; ones starting with `server/`, `docs/`, `web/`, `desktop/` or `cloudflare/` are from the
top of the repo.

A request goes `routers/` → `services/analysis.py` (the league's latest snapshot run through the engine, cached) →
`services/present.py` (engine objects turned into JSON) → the web app.

## Which files to read

| Job | Start with | Then, if needed |
|---|---|---|
| Add or change a field on a page | `services/present.py` | `routers/analysis.py`, `web/src/lib/types.ts` |
| Rankings, team, players, breakouts, news routes | `routers/analysis.py` | `services/present.py` |
| Trade routes and the trade board | `routers/trades.py` | `services/board.py` |
| Matchup page and simulate | `routers/matchups.py` | `services/odds.py` (win odds through the week) |
| Connect, import, settings, members, invites | `routers/leagues.py` | `schemas.py` |
| Refreshing from ESPN: when, how often, errors | `services/sync.py` | `scheduler.py`, `routers/cron.py` |
| Stale numbers after a change | `services/analysis.py` (`get_analysis`, `invalidate`) | |
| Admin trade rulings | `services/rulings.py` | `routers/rulings.py` |
| Rulings shared between desktop apps | `services/rulings_share.py` | `cloudflare/ai-proxy/CONTEXT.md` |
| League votes | `services/votes.py` | `routers/rulings.py` |
| The assistant: prompt, limits, key | `services/ai.py` | `routers/ai.py`, `docs/AI.md` |
| What the assistant can look up | `services/ai_tools.py` (`ToolBox`) | |
| NBA games panel, live scores | `services/games.py` | `game-predictor/CONTEXT.md` |
| Who moved in the rankings | `services/ranks.py` | |
| Health check, model card, connector list | `routers/meta.py` | |
| Live updates to open pages | `realtime.py` | `web/src/lib/realtime.ts` |
| Logins, tokens, encrypted cookies | `security.py`, `deps.py` | `routers/auth.py` |
| Settings and `FBB_` environment variables | `config.py` | `docs/ADMIN_GUIDE.md`, "Configuration" |
| Tables | `orm.py`, `db.py` | |
| Startup, serving the web build, local-only guard | `main.py` | `server/engine.py` |

## Skip

- The engine (`server/fbb/`), unless the number itself is wrong. Then go to `server/fbb/CONTEXT.md`.
- `docs/API.md` in full: search it for the route.

## Good to know

- There are no database migrations. New tables appear by themselves, but a new column on an old table won't be added
  to the databases people already have.
- Each desktop app has its own database. Only rulings and votes travel between them, through the Cloudflare Worker.
- The desktop engine serves one local user, and the same code also runs as a shared website. Check both when you
  change logins or permissions.
- A changed route needs `docs/API.md`, and `web/src/lib/types.ts` if its JSON changed.

## Tests (in `server/tests/`)

| Changed | Run |
|---|---|
| Routes, sync, leagues, invites | `test_api.py` (some need the internet: `-m "not network"` skips them) |
| JSON for the pages | `test_present.py` |
| Rulings and votes | `test_rulings.py` |
| Trade board | `test_board.py` |
| Assistant | `test_ai.py` |
| NBA games, matchup odds, rank changes | `test_games.py`, `test_odds.py`, `test_ranks.py` |
| Logins and saved ESPN cookies | `test_security.py` |
