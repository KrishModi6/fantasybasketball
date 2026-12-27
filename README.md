# Courtside

[![Latest version](https://img.shields.io/github/v/release/KrishModi6/fantasybasketball?label=version&color=e8590c)](https://github.com/KrishModi6/fantasybasketball/releases/latest)
[![Runs on Windows and Mac](https://img.shields.io/badge/runs%20on-Windows%20%7C%20Mac-1c7ed6)](https://github.com/KrishModi6/fantasybasketball/releases/latest)
[![Build status](https://img.shields.io/github/actions/workflow/status/KrishModi6/fantasybasketball/release.yml?event=push&label=build)](https://github.com/KrishModi6/fantasybasketball/actions/workflows/release.yml)
[![MIT license](https://img.shields.io/github/license/KrishModi6/fantasybasketball?color=2f9e44)](LICENSE)

**Courtside is a free desktop app for ESPN fantasy basketball managers: it shows whether a trade or pickup really helps your team by playing out the rest of your season with it and without it.**

![A trade checked in Courtside's demo league: each team's grade, the change per week with its likely range, the chance it helps, the case for and against, and playoff and title odds before and after](docs/images/trade-verdict.png)

**[Download for Windows or Mac](https://github.com/KrishModi6/fantasybasketball/releases/latest)** · [Try the demo league](#try-it-in-two-minutes) · [How accurate is it?](#how-accurate-is-it) · [How it compares](#how-it-compares)

It reads your league's scoring, rosters, schedule and playoff bracket from ESPN, and never changes anything there.

## Try it in two minutes

No account, no ESPN login and no fantasy team needed.

1. **[Download the latest release](https://github.com/KrishModi6/fantasybasketball/releases/latest)** (about 180 MB): the `.exe` for Windows, or the `.zip` for a Mac with an M1 chip or newer and macOS 14 or newer.
2. Open it, choose **Demo league**, and press **Create demo league**.
3. Open **Trades**, choose two teams, tick a player on each and press **Evaluate trade**.

The app isn't signed with a paid certificate, so Windows and macOS both ask you to approve it once. If Windows says "Windows protected your PC", click **More info**, then **Run anyway**. On a Mac, follow the steps on the [release page](https://github.com/KrishModi6/fantasybasketball/releases/latest). After that it updates itself.

### Or run it from the source code

A few minutes, mostly downloads. You need Git, Python 3.11 or 3.12 (not 3.13 yet) and Node 22.12 or newer.

**Windows (PowerShell)**
```powershell
git clone https://github.com/KrishModi6/fantasybasketball.git
cd fantasybasketball\web
npm ci
npm run build
cd ..\server
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

**macOS or Linux** (on a Mac, use an M1 chip or newer with macOS 14 or newer, and run `brew install libomp` first)
```bash
git clone https://github.com/KrishModi6/fantasybasketball.git
cd fantasybasketball/web
npm ci && npm run build
cd ../server
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --port 8000
```

Open http://localhost:8000, create an account (it stays on your computer) and choose **Demo league**. The assistant needs your own OpenAI key. To change the code, see [CONTRIBUTING.md](CONTRIBUTING.md).

## What it does

- **Trades.** Both rosters are replayed day by day for the rest of the season. You get one of seven grades, from strong win to strong loss, with the chance the trade helps, an 80% range, and your playoff and title odds before and after. When it's a close call, it says so. It can also search the league for trades that work for both teams.
- **Waivers and lineups.** Every pickup is tested against your real lineup, and you see who to start each day. A streamer counts for this week. After that his spot counts as a typical waiver pickup, unless he's better than one, so an ordinary streamer doesn't move your rest-of-season numbers.
- **Matchups.** This week, played out 10,000 times: your chance to win, the likely score range, and which players swing it.
- **Rankings.** Every team over the next three weeks and the rest of the season, with projected records and playoff and title odds.
- **Projections you can open up.** Each one blends ESPN's projection, a simple statistical one and a machine learning model. The preseason projection fades gradually all season as real games come in. When a teammate is hurt, the players around him move, most of all those who share his position.
- **Luck.** Expected fantasy points compare what a player scored with what his chances were worth, so buy-lows and sell-highs stand out.
- **An assistant.** Ask in plain English. It's set up to quote only Courtside's own numbers. Your question and the league details used to answer it, such as team and manager names, go to OpenAI, which writes the answer.
- **Your whole league.** Invite codes, a shared trade board, fair or not fair votes, and admin rulings.
- **Search.** Press `/` or `Ctrl+K` anywhere to jump to a player, team or page.

It works for head-to-head points and category leagues, and points leagues are the better tested. Roto leagues are not modelled.

![This week's matchup in the demo league: both teams' likely scores, the winning margin, the players it turns on and the best pickups for each side](docs/images/matchup.png)

## How accurate is it?

The figures below are previously reported backtest results; they have not been independently reproduced for this v7.5 review and should not be treated as guarantees.

Each season was predicted using only the seasons before it, then compared with ESPN's own preseason projections, for players with 20 or more games. Lower is better in the first three columns.

| Preseason projection | Miss per game (fantasy points) | Miss per game, big misses weighted more | Miss on season totals | Ranking match (1 is perfect) |
|---|---|---|---|---|
| Last season repeated | 4.80 | 6.08 | 514 | 0.668 |
| Simple statistical projection | 4.56 | 5.83 | 469 | 0.704 |
| ESPN | 4.57 | 5.79 | 507 | 0.736 |
| Machine learning alone | 4.41 | 5.60 | 456 | 0.729 |
| **Courtside's blend** | **4.33** | **5.49** | **446** | **0.737** |

That is 5% closer than ESPN per game and 12% closer on season totals, and closer per game in all four seasons tested (2021-22, 2023-24, 2024-25 and 2025-26). On ranking players in order, the two are tied. Two other seasons were left out, because ESPN had updated its stored projections partway through them. The simulator also checks itself against real games twice a day. [How it was tested](docs/METHODOLOGY.md#2-backtest).

**During the season**, the reported replay covers three past seasons (2023-24 to 2025-26). The recency replay (`server/scripts/backtest_recency.py`) uses final ensemble weights fitted on all out-of-fold seasons, including evaluation seasons, so it is not strictly as-of-time. These figures are exploratory:**

| | Before | Courtside 7.4 |
|---|---|---|
| Rest-of-season points per game, average miss right after a player's 15th game | 4.62 | **3.74** |
| What players really scored with 20 to 30% of their team out | 8% over the projection | **under 1% over** |
| A fantasy team's weekly score, typical miss (about 1,300 points a week) | 151 | **146** |
| Weekly win odds, error score (0.25 is a coin flip) | 0.194 | **0.191** |

Trades were tested the same way, in made-up points leagues played out with real box scores. The ones graded **strong win** helped that team 88% of the time, **moderate win** 79% and **fair** 50%. A trade grade is a lean, not a promise. [More on trades](docs/METHODOLOGY.md#6-trades).

## How it compares

| | Courtside | ESPN's own app | Basketball Monster | Hashtag Basketball | FantasyPros |
|---|---|---|---|---|---|
| **Price** | Free, open source | Free | Some tools free, paid membership with season-adjusted pricing | Some pages free, league tools $2.50 a month | One league free, plans from $3.99 a month billed yearly |
| **Leagues it reads** | ESPN (others by CSV file) | ESPN | Yahoo, ESPN, Fantrax, CBS, Sleeper and more | Yahoo, ESPN, Fantrax, Sleeper | Yahoo, ESPN, Sleeper, CBS, Fantrax and more |
| **Roto leagues** | No | Yes | Yes | not stated | Yes |
| **What a trade check shows** | Grade, chance it helps, 80% range, playoff and title odds | not stated | Effect on current and projected standings | Effect on every team's projected power ranking | Trade analyzer on paid plans, details not stated |
| **This week's matchup** | Chance to win, from 10,000 simulations | Live scoring, odds not stated | Matchup planner | Planner with a projected final score | not stated |
| **Accuracy test published** | [Yes](docs/METHODOLOGY.md#2-backtest) | not stated | not stated | not stated | not stated |
| **Articles and analysts** | No | Yes | Yes | Yes | Yes |
| **Where it runs** | Windows and Mac app | Web and phone | Web, plus a phone news app | Web | Web |

Checked on 23 Dec 2026 against the public pages of [ESPN](https://support.espn.com/hc/en-us/articles/360003913632-Scoring-Formats), [Basketball Monster](https://basketballmonster.com/membership.aspx), [Hashtag Basketball](https://hashtagbasketball.com/premium/) and [FantasyPros](https://www.fantasypros.com/premium/plans/). "Not stated" means those pages didn't say, not that the feature is missing. Pricing for Basketball Monster, Hashtag Basketball and FantasyPros was checked on 27 Dec 2026; prices and plans can change.

**Pick something else if** you play on Yahoo, Sleeper or Fantrax and want rosters to update on their own, you play roto, or you want analysts' articles. The other tools in the table do that better.

## Set up your ESPN league

1. Open your league on [ESPN Fantasy Basketball](https://www.espn.com/fantasy/basketball/) in a browser and copy the whole address. It should contain `leagueId=` and a number.
2. In Courtside, choose **Connect ESPN**, paste the address, pick the season and press **Connect league**.
3. If ESPN refuses access, your league is private. Add your [two ESPN cookies](docs/USER_GUIDE.md#finding-your-espn-cookies) and try again. They're stored encrypted and only used to read your league. Treat them like a password.
4. Pick your team, then press **Invite** to bring in the rest of your league.

Someone already sent you an invite? Choose **Join with invite** and paste it. On Yahoo, Sleeper or a spreadsheet? Choose **Import file** and upload a [CSV of each team's players](docs/USER_GUIDE.md#importing-from-a-file); you'll need a new file after each roster move. There's also an experimental Flaim connector, which is **not working**.

A league can share one website instead, which also works on phones: see [Deploying](docs/DEPLOY.md).

## What's in the repository

| Folder | What it holds |
|---|---|
| `server/` | The engine (`fbb/`), the FastAPI server around it (`app/`), trained models, player history, backtests and tests |
| `web/` | The React and TypeScript screens, for the website and the desktop app |
| `desktop/` | The Electron app, installers and self-update |
| `cloudflare/ai-proxy/` | The small service behind the assistant and shared rulings and votes |
| `game-predictor/` | A separate program that predicts NBA games |

## Learn more

- [User guide](docs/USER_GUIDE.md): every page, explained
- [Methodology](docs/METHODOLOGY.md): how each number is made and tested, and its limits
- [Development](docs/DEVELOPMENT.md): full layout, packaging, releases, auto-update, deploying and retraining
- [Admin guide](docs/ADMIN_GUIDE.md), [connectors](docs/CONNECTORS.md), [AI assistant](docs/AI.md), [API](docs/API.md) and [AWS](docs/AWS.md)
- [What's new in each version](desktop/release-notes.md)

## Contributing

Bug reports, ideas and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) covers setup, tests and good first issues.

## License

The code is under the [MIT License](LICENSE). The player statistics in the repository came from ESPN and NBA.com, and the license doesn't cover them. The game predictor is trained on [sportsdataverse](https://github.com/sportsdataverse/sportsdataverse-data) data (CC BY 4.0).

Courtside is an independent project. It isn't affiliated with or endorsed by ESPN or the NBA.
