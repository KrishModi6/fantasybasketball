# docs: which page answers what

Paths are from this folder; ones starting with `server/`, `web/` or `desktop/` are from the top of the repo.
Most of these are long. Find the heading, then read only that section.

## Looking something up

| Question | Open |
|---|---|
| How a number is worked out or was tested | `METHODOLOGY.md`, one section (below) |
| Building, packaging, signing, updates, retraining | `DEVELOPMENT.md` |
| A route's inputs and JSON | `API.md` (search for the route) |
| What a page in the app does | `USER_GUIDE.md`, "Pages" |
| Reading ESPN, file import, a new connector | `CONNECTORS.md` |
| The assistant, its key and its limits | `AI.md` |
| The S3 bucket, tracking feed, daily sims check | `AWS.md` (sections 1, 1b and 4) |
| Settings, backups, rulings and votes on a server | `ADMIN_GUIDE.md` |
| Putting a shared website online for free | `DEPLOY.md` |

## METHODOLOGY.md by section (about 25,000 tokens in all)

| Section | Covers |
|---|---|
| "Which calculation feeds which page" | The map of the engine. Start here if unsure |
| 1.1 to 1.4 | Preseason projections and how they're blended |
| 1.5 | How this season's games count |
| 1.5.1 | Expected fantasy points (xFP) |
| 1.5.2 | First games of a season and after an absence (the longest section) |
| 1.5.3 to 1.5.5 | Teammates out, return dates, games left |
| 1.6 | The small news adjustments |
| 2 | The projection backtest |
| 3 | Rankings, playoff and title odds |
| 4 | The matchup simulator and its calibration |
| 5 and 6 | Add/drop advice, then trades |
| 7 | Player value, breakouts, NBA game predictions |

## When something changes, update

| Changed | Update |
|---|---|
| How a number is worked out | `METHODOLOGY.md` |
| A route or its JSON | `API.md` |
| What people see on a page | `USER_GUIDE.md` |
| A setting or environment variable | `ADMIN_GUIDE.md` |
| A connector or import format | `CONNECTORS.md` |
| Assistant tools or limits | `AI.md` |
| Packaging, releases, retraining | `DEVELOPMENT.md` |
| Anything on AWS | `AWS.md` |
| A file or folder moved | The `CONTEXT.md` that names it |

Release notes are in `desktop/release-notes.md` and change only when a release is cut.

## Skip

- `images/`: pictures for the README and the GitHub preview.

## Writing

Short and plain, with no em dashes. The repository is public: no account numbers, emails, keys or league details.
