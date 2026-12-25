# API reference

Base URL: your server, e.g. `http://localhost:8000`. Interactive docs (Swagger UI) are at `/docs` and the OpenAPI schema at `/openapi.json`.

**Auth.** `Authorization: Bearer <token>` using the token returned by `/api/auth/register` or `/api/auth/login` (JWT, HS256, 14-day expiry). Every league endpoint requires membership; a league you're not in returns `404`, the same as one that doesn't exist. Owner-only endpoints return `403` for members.

**Errors.** JSON `{"detail": "message"}`; validation errors use FastAPI's `detail` array.

**Rate limits.**
- Login and registration: 10 per minute per IP/email.
- Manual sync: once per 5 minutes for members; owners are exempt.

## Auth
| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/auth/register` | `{email, password (≥8), display_name}` | `{token, user}` |
| POST | `/api/auth/login` | `{email, password}` | `{token, user}` |
| GET | `/api/auth/me` | | `user` |

## Leagues
| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/api/leagues` | any | Your leagues, with `member_count` and `team_count` (teams in the latest snapshot; `null` before the first sync) |
| POST | `/api/leagues` | any | `{source: "espn"\|"demo"\|"flaim", name?, season, espn?: {league_id, espn_s2?, swid?}, flaim?: {flaim_token, platform, league_id}, team_count?}`. Runs the first sync inline; `400` with ESPN's error if the league can't be read |
| POST | `/api/leagues/import` | any | multipart `file` (.csv/.json, ≤8 MB), `name`, `season` |
| GET | `/api/leagues/{id}` | member | League, teams (with who claimed them), settings, sync status (`sync.retry_at`: after a failed refresh, when it's tried again on its own), your role/team, and `me.is_admin` (whether you can rule on its trades) |
| PATCH | `/api/leagues/{id}` | owner | `{name?, sync_interval_hours?, espn?}`. Blank cookie fields keep stored values |
| DELETE | `/api/leagues/{id}` | owner | |
| PUT | `/api/leagues/{id}/settings` | owner | `{kind, points, categories, roster_slots?}`. Demo/file leagues only |
| POST | `/api/leagues/{id}/sync` | member | Starts a background refresh (`202`). `?auto=true` when the page refreshes old data on its own: a failure then shows in the header without a pop-up (`sync_failed` event with `reason: "auto"`) |

## Members & invites
| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/api/leagues/{id}/members` | member | |
| POST | `/api/leagues/{id}/members/me/team` | member | `{team_id \| null}`: claim/release your team (`409` if taken, `404` if the league has no such team) |
| PATCH | `/api/leagues/{id}/members/{user_id}` | owner | `{team_id?, role?}` (`404` if the league has no such team; a member who had the team loses it; `team_id: null` leaves them without one) |
| DELETE | `/api/leagues/{id}/members/{user_id}` | owner, or self | Leave / remove |
| GET / POST | `/api/leagues/{id}/invites` | owner | POST `{expires_in_days?, max_uses?}` → `{code, url, …}` |
| DELETE | `/api/leagues/{id}/invites/{code}` | owner | Revoke |
| GET | `/api/invites/{code}` | **public** | Preview: league name, owner, teams and whether claimed |
| POST | `/api/invites/{code}/accept` | any | `{team_id?}` → `{league_id}` |

## Analytics
| Method | Path | Returns |
|---|---|---|
| GET | `/api/leagues/{id}/rankings` | `{teams: TeamStrength[], scoring, as_of}`. Rank and power score (next 3 weeks), rest-of-season rank and score, `recent_form` (all-play win rate over the last `form_weeks` weeks), pts/week, projected record, playoff/title odds, current matchup, `previous` (`{rank, ros_rank, power_score, days_ago}` from about a week ago, or `null`) and `explanation`, which includes `strengths` and `weaknesses` (`[{kind, text}]`) |
| GET | `/api/leagues/{id}/teams/{team_id}` | Roster with projections, expected starts and pts/week, upcoming weeks (mean ± sd), strength |
| GET | `/api/leagues/{id}/teams/{team_id}/report` | `{weaknesses, moves, streaming}`. An add/drop move's `drop` is `null` when it needs nobody dropped, `to_ir`/`to_ir_name` is who has to move to IR first to open the spot, and `also` says who a full team then has to drop when someone comes off IR (`null` when nobody). `streaming` has `adds_used`, `adds_left`, `win_prob`, `moves` (each with `win_prob_gain` and `ros_cost`) and `plan`, a day-by-day plan for one roster spot (`steps: [{date, add, drop, games}]`), or `null` |
| GET | `/api/leagues/{id}/teams/{team_id}/lineup?days=7` | Optimal daily lineups with a confidence per start |
| GET | `/api/leagues/{id}/players?status=all\|fa\|rostered&pos=&q=&team_id=&sort=&limit=` | Player table. `week_fp_pg` and `week_fp` are his next 7 days, with his own and his teammates' injuries counted; `fp_pg` is his level for the season. `games_out` is his team's games until he's more likely back from an injury than not, `games_lost` how many the absence is expected to cost over the rest of the season (what every value counts) |
| GET | `/api/leagues/{id}/players/{player_id}` | Full projection breakdown: sources and weights, adjustments, SHAP factors, game log, seasons, news, daily trend, override |
| PUT / DELETE | `/api/leagues/{id}/players/{player_id}/override` | `{minutes_pct ∈ [−0.15, 0.15], out_games?, note}` (league-wide, logged). `out_games` counts from when it's saved: the player's page shows what's left, and it ends once he plays |
| GET | `/api/leagues/{id}/breakouts?status=all\|fa\|rostered&limit=` | Breakout candidates, most likely first → `{season, players, total, on_pace, model}`. Each player has `probability` (set before the season), `last_fp_pg`, `breakout_line`, this season's `season_fp_pg` and `games_played`, `on_pace`, Courtside's `proj_fp_pg` and `reasons` (`[{factor, effect, direction}]`). `model` has the breakout definition and the backtest |
| GET | `/api/leagues/{id}/news` | ESPN headlines with linked players |
| GET | `/api/leagues/{id}/activity` | League feed |

A league with no data yet returns `409` from analytics endpoints, with the last sync error. When two people save the same new thing at the same moment, such as the first adjustment to a player, one of them gets a `409` and can try again.

## Matchups
| Method | Path | Notes |
|---|---|---|
| GET | `/api/leagues/{id}/matchups?matchup_period=` | Every week (played ones first, `is_final: true`) plus that week's scheduled matchups with quick (Normal-approximation) projections and win probabilities (`home_cats`/`away_cats`: the categories each should win, `null` in a points league). For a week already played, `final: true` and `results` instead: each matchup's final `home_score`/`away_score` (points, or categories won), `winner` (`HOME`/`AWAY`/`TIE`, from the scores until ESPN closes the week) and `consolation`. Defaults to the current week, or the last one once the season is over |
| GET | `/api/leagues/{id}/matchups/odds?matchup_period=&team_a=&team_b=` | How a matchup's win odds moved through its week, from team A's side. Every refresh saves the simulator's odds (default seed and 10,000 runs) for each matchup of the current week, and on a week's last day for next week's too. `points`: every saved reading (`at`, `a_win`, `b_win`, `tie`, `a_score`/`b_score` scored so far). `days`: each game day played so far with `odds`, the last reading before its first tip-off and after the previous game day's (`null` if none). `result` (`a_score`, `b_score`, `winner`: `A`/`B`/`TIE`) once the week is over. `start`/`end`: midnight US Eastern at the week's ends. `scheduled: false` (and nothing else) when the teams don't meet that week; `404` for an unknown team |
| POST | `/api/leagues/{id}/matchups/simulate` | `{team_a, team_b, matchup_period, exclude?: [player_id], sims?: 500–20000 (default 10000), seed?}` → win/tie probabilities, score and margin histograms, per-day and per-player results (`swing`, 80% range), category table for category leagues with the `most_competitive` and `deciding` categories, `key_players`, each team's `opportunities` (pickups that raise its chance the most) and `precision` (`{standard_error, half_gap, converged}`). Any two teams can be paired, not just scheduled opponents. `422` if the week is over or the teams are the same |

## Trades
| Method | Path | Notes |
|---|---|---|
| POST | `/api/leagues/{id}/trades/evaluate` | `{team_a, team_b, a_gives: [player_id], b_gives: [player_id]}` → `{teams, moves, sides[2], players, math, summary, fairness}`. Three-team trade: add `team_c`, `c_gives` and `send_to: {player_id: team_id}` (the team that gets each player); `sides` then has three entries. `fairness.reason` says in plain words why a balanced trade is balanced (empty for any other trade). Each side lists `auto_drops` and `auto_adds` (forced by roster size), `open_spot_adds` (free agents its open spots get either way, part of the comparison) and `counted_as_pickups` (`[player, free agent]`: players traded away or dropped who project below a pickup, valued as that pickup). `closed` is true once the league's trade deadline has passed; the four finders below return it too |
| GET | `/api/leagues/{id}/trades/suggestions?team_id=&sizes=1-1,2-2&partner_id=` | Ranked trade ideas for the listed package sizes (give-get, 1 to 3 each way, e.g. `sizes=3-3`). Without `sizes`: every size up to `max_give`-for-`max_get` (default 2, at most 3), or only that size with `exact=true` |
| GET | `/api/leagues/{id}/trades/offers?team_id=&target=&target=&give=1,2,3` | What to offer for 1 to 3 players (`target`, repeated) who are all on one other team. `give` lists how many of your players an offer may include. → `{partner_id, partner_name, get, get_names, offers, closest, checked}`: `offers` are the ones the partner accepts (doesn't lose on Courtside's projection or on the season averages, and gets a player nearly as good as the best one it sends), best for you first; `closest` (only when there are none) are the refusals that came nearest. `422` with a message saying what to fix if the targets are free agents, your own players or on two teams |
| GET | `/api/leagues/{id}/trades/asks?team_id=&player=&player=&partner_id=&get=1,2,3` | What to ask for 1 to 3 of your own players (`player`, repeated) from `partner_id`, or from every other team without it. `get` lists how many of their players a package may include. → `{partner_id, partner_name, give, give_names, offers, closest, checked}`: `offers` (each with its `partner_id`, `get` and `get_names`) are fair to both teams (on Courtside's projection and on the season averages, with the best player in the deal coming back with one nearly as good), the most for you first; `closest` (only when there are none) are the partner's refusals that came nearest. `422` with a message if the players aren't yours |
| GET | `/api/leagues/{id}/trades/three-team?team_id=&partner_id=` | Three-team rotations: you send one player to a team, it sends one to a third, which sends one back to you. Optional `partner_id` (repeat it to fix both other teams) keeps rotations with those teams. → `{suggestions, checked}`; each has `teams` (you first), `moves` (with `name`), `give`, `get`, your deltas, `partners` (`team_id`, `team_name`, `delta_ros`, `delta_pct`), `fairness`, `summary` |
| GET / POST | `/api/leagues/{id}/trades/board` | POST = evaluate + share `{…trade, note}`; re-scored after every refresh. GET rows include `teams` and `moves` (`{player_id, from_team, to_team}`) for two- and three-team trades, and `ruling` (`"fair"`, `"unfair"` or `null`), the league admin's call |
| DELETE | `/api/leagues/{id}/trades/board/{post_id}` | Author or owner |
| GET | `/api/leagues/{id}/trades/review` | League admin only (`403` otherwise). → `{reach, trades}`. `reach` is who a ruling reaches: `members` (shared server), `league` (everyone's desktop apps) or `this_copy`. Each trade: `key`, `at`, `on_espn`, `post` (`{id, author, note}` or `null`), `status` (`open`, `done`, `stale` or `gone`), `status_note`, `trade` (`{teams, moves, text}`), `numbers` (`{sides, fairness, summary, completed}`, or `null`; `completed` means they come from undoing a finished trade) and `ruling` |
| POST | `/api/leagues/{id}/trades/admin-code` | Owner of this copy. `{code}` (up to 200 characters). Makes this copy the league's admin if the Worker says the code holds the league, and returns `{is_admin: true}`. `403` if it doesn't, `503` if the Worker can't be reached, `400` outside an ESPN league in the desktop app |
| GET | `/api/leagues/{id}/trades/votes` | Members. The league vote → `{reach, trades}`: the trades `review` lists that went through (`on_espn`, or `status: "done"`), each with `votes` (`{open, fair, unfair, mine}`) |
| PUT / DELETE | `/api/leagues/{id}/trades/votes/{key}` | Members. `{vote: "fair"\|"unfair"}` casts or changes this member's vote; DELETE takes it back. `409` for a trade that hasn't gone through. `503` in a desktop app when the Worker can't be reached (nothing is saved) |
| GET | `/api/leagues/{id}/trades/rulings` | Members. The league admin's rulings, newest first: `{key, ruling, note, trade, numbers, decided_at, pending}`. `numbers` is a copy from when the ruling was made; `pending` means it hasn't reached the rest of the league yet |
| PUT | `/api/leagues/{id}/trades/rulings/{key}` | League admin only. `{ruling: "fair"\|"unfair", note?}` (note up to 500 characters). Makes or changes a ruling and returns it. `404` if the trade isn't on the board or in the recent moves and has no ruling; `403` if the Worker says another copy is the admin |
| DELETE | `/api/leagues/{id}/trades/rulings/{key}` | League admin only. Withdraws a ruling. `503` if it has reached the rest of the league and the Worker can't be reached, in which case it still stands |

### `TradeSide`
```json
{"team_id": 1, "team_name": "…", "gives": ["…"], "receives": ["…"], "auto_drops": [], "auto_adds": ["…"],
 "before_ros": 28777, "after_ros": 30143, "delta_ros": 1366, "delta_pct": 0.047, "delta_per_week": 57.6,
 "delta_this_week": 12.0, "delta_playoffs": 183, "raw_value_delta": -451,
 "before_playoff_odds": 0.76, "after_playoff_odds": 0.94, "before_title_odds": 0.27, "after_title_odds": 0.49,
 "unit": "points", "grade": "strong win", "p_gain": 0.91, "delta_sd_per_week": 43.0,
 "range_low_per_week": 2.5, "range_high_per_week": 112.7, "delta_near_per_week": 61.0,
 "reason": "…", "advantages": ["…"], "disadvantages": ["…"], "risks": ["…"],
 "stats": [{"stat": "REB", "delta_per_week": 12.1}], "categories": [],
 "verdict": "advantageous"}
```
- `grade`: `strong win`, `moderate win`, `slight advantage`, `fair`, `slight disadvantage`, `moderate loss` or `strong loss`, from `p_gain`, the chance the trade helps this team (METHODOLOGY §6). `verdict` is its short form (`advantageous`, `neutral`, `disadvantageous`), kept for older clients.
- `unit`: what the numbers are in, `points` or, in a category league, `categories` won. `delta_per_week` and `delta_near_per_week` (this week and the next two) are a week, `delta_ros` and `delta_playoffs` are totals, `delta_this_week` is this week's, and `delta_pct` is a share of `before_ros` (0.047 = 4.7%). `raw_value_delta` is the difference in the players' own rest-of-season value: points, or category value (G-scores) in a category league.
- `categories` (category leagues) lists each one: `{category, before, after, delta, change, before_total, after_total}`. `before` and `after` are the chances of winning it in a week.

## Meta
| Method | Path | Notes |
|---|---|---|
| GET | `/api/health` | `{ok: true}` |
| GET | `/api/model` | Model card: backtest, blend weights, priors, data audit |
| GET | `/api/games` | NBA game predictions for today and tomorrow (US Eastern) → `{available, generated_at, data_through, injuries, backtest: {games, accuracy, elo_accuracy, home_accuracy}, days: [{date, games}]}`. Each game has `home`, `away`, `tip`, `status` (`scheduled`, `live`, `final`), `home_win`, `home_score`, `away_score`, `home_range`, `away_range`, `home_pts`, `away_pts` (the real score once it starts), `period`, `clock` (`"Q3 4:12"`, `"Halftime"`), `live_home_win` (the home team's chance from here; these three are set only while the game is on), `factors` (`{factor, points}`, from the home team's side), `home_out`, `away_out`, `home_questionable`, `away_questionable`. Read from the file the **Game predictions** workflow publishes (`FBB_GAMES_URL`; empty turns it off), cached 15 minutes, with the last good copy kept on disk. Games that have tipped off and aren't final get ESPN's live score and clock (`FBB_GAMES_SCORES_URL`; empty turns it off), cached 20 seconds. `{available: false}` when there is nothing to show |
| GET | `/api/connectors` | Available connectors and what each needs |
| GET | `/api/import/example.csv` | Example import file |

## Realtime
`GET ws(s)://host/api/ws/leagues/{id}?token=<jwt>`. Members only; the server closes the socket with code `4401` otherwise. The server pushes JSON events; clients may send any text as a keep-alive.

```json
{"type": "sync_started" | "sync_completed" | "sync_failed" | "roster_moves" | "trade_shared" | "trade_removed" |
         "trade_ruled" | "trade_voted" | "member_joined" | "member_updated" | "override_changed" | "settings_changed",
 "at": "2026-10-21T22:01:00Z", "...": "event-specific fields"}
```
