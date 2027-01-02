# server: the Python side

The engine, the API around it, the scripts that train and test the models, and every server test.
Paths are from this folder; ones starting with `docs/`, `desktop/` or `.github/` are from the top of the repo.

## Where to go

| Job | Open |
|---|---|
| How a number is worked out | `fbb/CONTEXT.md` |
| Routes, league refresh, rulings, votes, assistant, database | `app/CONTEXT.md` |
| How the desktop app starts the engine | `engine.py`, then `courtside-engine.spec` |
| Test a change to a number | the backtest below |
| Retrain a model | `docs/DEVELOPMENT.md`, "Retraining" |
| The AWS daily sims check | `scripts/daily_sims.py`, then `docs/AWS.md` section 4 |
| A local account with a demo league | `scripts/seed_dev.py` |

## Backtests

Run from `server/` as `python -m scripts.<name>`. The top of each file says how to run it.

| Checks | Script |
|---|---|
| Preseason projections, and trains the model | `scripts/train_model.py` |
| How fast in-season games count | `scripts/backtest_recency.py` |
| Who plays, and how many games | `scripts/backtest_availability.py` |
| When injured players come back | `scripts/backtest_returns.py` |
| The teammate factor | `scripts/backtest_teammates.py` |
| xFP against what really happened | `scripts/backtest_xfp.py` |
| Breakouts, and trains that model | `scripts/train_breakout.py` |
| Matchup and season odds | `scripts/backtest_sims.py` |
| Category leagues | `scripts/backtest_categories.py` |
| Power rankings | `scripts/backtest_rankings.py` |
| Trade grades | `scripts/backtest_trades.py` |

## AWS scripts

- `scripts/daily_sims.py`: what the check does, and the `ENGINE` version its league pool belongs to.
- `scripts/daily_lambda.py` and `scripts/sims_lambda.py`: the two Lambda functions.
- `scripts/deploy_lambdas.py`: gives them new code. `.github/workflows/update-sims.yml` runs it for every release.
- `scripts/push_tracking_s3.py`: backs up NBA.com tracking and publishes this season's file. `scripts/fetch_tracking.py`
  downloads it, from a home connection only.

## Tests

- Run `.venv/Scripts/python -m pytest` from here. The whole suite takes a few minutes, so name a file while working.
- A Git worktree has no `.venv` of its own: use the main checkout's.
- `tests/test_api.py` needs the internet. Skip that part with `-m "not network"`.
- `tests/factories.py` makes small leagues for tests, and `tests/conftest.py` sets the environment they run in.
- `fbb/CONTEXT.md` and `app/CONTEXT.md` say which test file covers what. For scripts: `tests/test_backtest_sims.py`,
  `tests/test_daily_sims.py`, `tests/test_deploy_lambdas.py`, `tests/test_push_tracking_s3.py`.

## Skip

- `data/`: datasets and trained models, up to 6.7 MB each. The one worth opening is `data/model/metrics.json`.
  Everything in `data/history/` and `data/model/` ships inside the desktop app, so don't put notes there.
- `tests/golden/`: saved numbers. `tests/test_golden.py` prints what moved.
- `tests/test_engine.py` in full (about 23,000 tokens): search it for the function you changed.
