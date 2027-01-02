# game-predictor: who wins NBA games

A separate program with its own Python environment, model and tests. It shares no code with the fantasy engine. A GitHub
workflow publishes its picks, and Courtside's NBA games panel reads that file.
Paths are from this folder; ones starting with `.github/`, `server/` or `web/` are from the top of the repo.

## Which files to read

| Job | Start with | Then, if needed |
|---|---|---|
| Commands and options | `README.md`, "Use" | `gamepred/__main__.py` |
| Where the data comes from, injuries, schedule | `gamepred/data.py` | |
| What the model knows before a game | `gamepred/features.py` | |
| Training and the backtest | `gamepred/model.py` | `models/metrics.json` |
| One prediction, its factors, lineup what-ifs | `gamepred/predict.py` | `gamepred/simulate.py` |
| The published file | `gamepred/publish.py` | `.github/workflows/game-predictions.yml` |
| The panel in the app, live scores | `server/app/services/games.py` | `web/src/components/GamesPanel.tsx` |

`README.md` explains the method and how accurate it is. Read it before changing the model.

## Skip

- `server/fbb/`: the fantasy engine has nothing to do with this.
- `models/game_model.joblib`: the trained model.
- `data/`: downloaded box scores, not in Git.

## Good to know

- The desktop app can't run this program, so a change reaches people through the published file.
- If the published file's shape changes, `server/app/services/games.py` has to read both, because people have older
  copies of the app.
- `gamepred/features.py` builds each row before adding the game's result. Keep that order, or the model sees the future.

## Check your work

From this folder, with its own `.venv`: `python -m pytest`. `tests/test_gamepred.py` covers the features and the model,
and `tests/test_publish.py` the published file.
