# server/fbb: the engine

Turns a league snapshot into projections, odds, rankings and trade grades. It never imports from `server/app/`.
Paths are from this folder; ones starting with `server/`, `docs/` or `web/` are from the top of the repo.

The order things are worked out: `connectors/` (snapshot) → `projections.py` (a player's level) → `context.py`
(a player on a day, then a roster's week) → `rosters.py` (rest of the season) → `strength.py`, `matchup_sim.py`,
`improve.py`, `trades.py`. Each number is worked out in one place, so fix it there, not on the page that shows it.

## Which files to read

| Job | Start with | Then, if needed |
|---|---|---|
| A player's projection looks wrong | `projections.py` (`ProjectionEngine`) | `baseline.py`, `ml/model.py`, `ml/features.py` |
| Injuries, return dates, games left | `projections.py` (`return_chances`, `season_availability`) | `context.py` (`back_by`, `p_play`), `connectors/espn.py` (`attach_injuries`) |
| Teammates out, form after a return | `context.py` (`teammates`, `form`) | `projections.py` (`return_factor`) |
| A team's week, daily lineups | `context.py` (`project_window`), `lineup.py` | `schedule.py` |
| Streamers, waiver pickups, IR stashes | `rosters.py` | `valuation.py` (`healthy_free_agents`) |
| Add/drop, streaming, lineup advice | `improve.py` | `rosters.py` |
| Trade grades | `trades.py` (`judge`, `TradeEvaluator`) | `uncertainty.py` (grades, chance, 80% range) |
| Trade finder, offers, asks, three-team | `trades.py` (`find_trades`, `find_offers`, `find_asks`, `find_three_team_trades`) | |
| Rankings, playoff and title odds | `strength.py` (`simulate_season`, `league_strength`) | `rosters.py` |
| This week's matchup odds | `matchup_sim.py` | `boxscore.py` (one game as random events) |
| Category leagues | `boxscore.py` (`CategoryScale`), `valuation.py` (`CategoryValuer`) | `matchup_sim.py` |
| Player value, VORP, replacement level | `valuation.py` | |
| Breakouts | `breakout.py` | `server/scripts/train_breakout.py` |
| Expected points (xFP), luck | `xfp.py` | `connectors/nba_stats.py` |
| Matchup weeks, game days, season dates | `schedule.py`, `constants.py` | `connectors/espn.py` (`parse_pro_schedule`) |
| Reading ESPN: scoring, rosters, scores | `connectors/espn.py` | `docs/CONNECTORS.md` |
| CSV or JSON import | `connectors/fileimport.py` | |
| The demo league | `connectors/demo.py` | |
| A new connector | `connectors/base.py` | `docs/CONNECTORS.md`, "Adding a connector" |
| What a field on a player, team or league means | `models.py` | |

`context.py`, `projections.py`, `strength.py` and `trades.py` are 900 to 1,350 lines each. Search for the function
named above and read around it, not the whole file.

## Skip

- `connectors/flaim.py`: experimental and not working.
- `enrich.py`, `history.py`: only loading ages, debut years and past seasons.
- `docs/METHODOLOGY.md` in full: open the section for the job (`docs/CONTEXT.md` lists them).

## Tests (in `server/tests/`)

| Changed | Run |
|---|---|
| Anything here | `test_golden.py` (fails when any number moves; its first lines say how to save new ones) |
| Projections, lineups, trades, strength, ESPN parsing | `test_engine.py -k <word>` (114 tests) |
| Injuries and returns | `test_injuries.py` |
| Matchup simulator | `test_matchup_sim.py` |
| Streamers, teammates, ESPN season settings | `test_season_rules.py` |
| Trades a careless formula gets wrong | `test_red_team.py` |
| Breakouts, xFP | `test_breakout.py`, `test_xfp.py` |
| Old bugs that must stay fixed | `test_review_fixes.py`, `test_redo_fixes.py` |

## Before you finish

- A changed number needs a backtest that shows it got more accurate (`server/CONTEXT.md` lists them) and an update
  to `docs/METHODOLOGY.md`.
- If the ranking formula changed, raise `RANKING_METHOD` in `strength.py`.
- If a release changes what the sims play or how they're scored, set `ENGINE` in `server/scripts/daily_sims.py` to
  its version.
