# Data connectors

Every source produces the same provider-neutral `LeagueSnapshot` (`server/fbb/models.py`), so the analytics never depend on where data came from. Connectors live in `server/fbb/connectors/`.

| Connector | Status | You supply |
|---|---|---|
| ESPN Fantasy | **Working, verified** against live 2026‑27 data | League ID; `espn_s2` + `SWID` cookies if the league is private |
| File import (CSV / JSON) | Working | A file |
| Demo | Working | Nothing |
| Flaim (MCP) | **Not working** (experimental) | See [Flaim](#flaim) |

## ESPN

Uses ESPN's v3 fantasy API, the JSON the ESPN website itself loads. It isn't officially documented, so parsing is defensive and pinned by tests.

- **League:** `lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons/{season}/segments/0/leagues/{id}`, with views `mSettings`, `mTeam`, `mRoster`, `mMatchupScore`, `mStatus`. From these we read:
  - settings (scoring type and items, lineup slot counts, matchup periods, playoffs and their seeding tiebreaker, acquisition limit, waiver period, trade deadline);
  - teams, owners, records and the pickups each has made this matchup;
  - rosters and lineup slots;
  - the matchup schedule and scores.
- **Scoring types:** head-to-head points, each category and most categories are modelled. Rotisserie and total-points leagues load, and the League tab says what isn't modelled there. It also lists any scored stat the projections leave out (ejections, technical fouls and the like), so nothing is dropped silently.
- **Players:** `view=kona_player_info` with an `X-Fantasy-Filter` header: the top ~650 players by ownership, with season totals for this and last season, ESPN's projection, and the last 20 game logs.
- **NBA schedule:** `/seasons/{season}?view=proTeamSchedules_wl`, games per team per scoring period (day).
- **Injuries and news:** `site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries` and `/news`.
- **Player ages:** `site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{id}`, cached in `data/history/athletes.json`.
- **Live matchup data:** points use `totalPointsLive` when present (it updates during the matchup). For category leagues, totals accrued so far come from `cumulativeScore.scoreByStat` (the `mScoreboard` view). Both field usages and every id mapping (stats, lineup slots, NBA teams) were cross-checked against the open-source [cwendt94/espn-api](https://github.com/cwendt94/espn-api), whose constants match this project's apart from naming aliases (`PHL`/`PHI`, `PHO`/`PHX`, `3PT%`/`3P%`).
- **Reliability:**
  - requests are spaced ≥ 0.35 s apart, process-wide;
  - 429/5xx responses are retried with back-off, honouring `Retry-After`;
  - a stale-cookie HTML response becomes a clear error message;
  - injury and news failures never block a sync.

**Private leagues.** Sign in at fantasy.espn.com. Open DevTools → Application → Cookies → `https://fantasy.espn.com` and copy `espn_s2` (a long string) and `SWID` (`{…}`). Paste them when connecting; the owner can update them later under League → Data and sync. They're stored encrypted (Fernet, key derived from `FBB_SECRET_KEY`).

## File import

**CSV**: one row per rostered player.
```csv
team,owner,player,slot
Court Vision,Alex,Nikola Jokic,C
Court Vision,Alex,Anthony Edwards,
Glass Cleaners,Jordan,Victor Wembanyama,
```
Only `team` and `player` are required. An optional `player_id` column takes ESPN player IDs and skips name matching.

**JSON roster spec**
```json
{
  "name": "My League",
  "season": 2027,
  "scoring": {"kind": "points", "points": {"PTS": 1, "REB": 1, "AST": 2, "STL": 4, "BLK": 4, "TO": -2,
                                           "FGM": 2, "FGA": -1, "FTM": 1, "FTA": -1, "3PM": 1}},
  "roster_slots": {"PG": 1, "SG": 1, "SF": 1, "PF": 1, "C": 1, "G": 1, "F": 1, "UT": 3, "BE": 3, "IR": 1},
  "teams": [{"name": "Court Vision", "owner": "Alex", "players": ["Nikola Jokic", "Anthony Edwards"]}],
  "records": {"Court Vision": {"wins": 3, "losses": 1}}
}
```

**Full snapshot.** A `LeagueSnapshot` JSON (same schema the server stores) is loaded as-is, for offline use. Files can be up to 8 MB.

Names are matched to ESPN's player pool after accent, punctuation and suffix normalisation ("Luka Dončić" = "luka doncic", "Jaren Jackson Jr." = "jaren jackson"). Unmatched names are listed in the league feed, and so is a player listed on two teams, who stays on the first. Stats, injuries and the schedule refresh from ESPN's public data on every sync. Rosters change only when you re-import or, for scoring, edit settings in the app.

## Flaim

[Flaim](https://flaim.app) connects ESPN, Yahoo and Sleeper leagues to AI assistants through one MCP endpoint, `https://api.flaim.app/mcp`.

**The adapter in `fbb/connectors/flaim.py` doesn't work.** Checked against the live server on 2026-11-30, without signing in:

- The server is up. It answers `initialize` and `tools/list`, and refuses a tool call without a sign-in (HTTP 401).
- **Wrong argument.** `get_league_info`, `get_roster` and `get_standings` require `season_year`. The adapter sends `season`.
- **Wrong year.** For basketball, `season_year` is the year the season *starts* (2026 for 2026-27). Courtside stores the year it ends (2027).
- **Rosters are per team.** `get_roster` is described as returning one team's roster (`team_id`). The adapter expects one reply with every team's players.
- **No practical sign-in.** The adapter asks you to paste an access token. Flaim signs apps in with OAuth (authorization code with PKCE, with client registration), which Courtside doesn't implement.

Fixing it means building that sign-in, correcting the arguments, fetching each team's roster and testing the replies against a real connected league. For ESPN leagues the direct connector already does this job without a third party, so use it, or the CSV import for Yahoo and Sleeper.

## Adding a connector

Subclass `LeagueConnector` (`fetch_snapshot()` returns a `LeagueSnapshot`; raise `ConnectorError` with a user-facing message). Then register it in `app/services/sync.py::build_connector` and `app/schemas.py::LeagueCreate`. Everything downstream works unchanged.
