# Development

How Courtside is built, packaged, released and deployed. To set up a copy you can change and to run the tests, start with [CONTRIBUTING.md](../CONTRIBUTING.md). To just try it, see the [README](../README.md).

- [Running it while you work](#running-it-while-you-work)
- [Project layout](#project-layout)
- [Desktop app](#desktop-app): Windows, Mac, releases, auto-update
- [Phones](#phones)
- [How it reads your league](#how-it-reads-your-league)
- [Deploying for your league](#deploying-for-your-league)
- [Retraining](#retraining)
- [AWS (optional)](#aws-optional)

## Running it while you work

You need Python 3.11 or 3.12 and Node 22.12 or newer. Python 3.13 doesn't work yet, because the pinned `numpy` has no build for it. LightGBM also needs an OpenMP library: `brew install libomp` on a Mac, `libgomp1` on a bare Linux install. On a Mac the pinned packages need an M1 chip or newer and macOS 14 or newer.

```bash
cd server
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
```
On macOS and Linux it's `.venv/bin/python` here and everywhere below. The repo already includes the historical dataset and a trained model. To rebuild either, see [Retraining](#retraining).

Start the API:
```bash
cd server
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
```

Start the web app in a second terminal (it passes `/api` on to port 8000):
```bash
cd web
npm install
npm run dev
```

Open http://localhost:5173, create an account, then choose **Demo league** or **Connect ESPN**. For a ready-made local account with a demo league, run `python -m scripts.seed_dev` in `server/`; the credentials are at the top of that script. While the API runs, its interactive docs are at http://localhost:8000/docs.

If `web/dist` exists (after `npm run build`), the API serves the website itself on port 8000, so one terminal is enough. That's what the README's quickstart does.

### Before your first commit

The repository is public, so turn on the check that stops a commit with something private in it (login caches, key files, API keys, email addresses). Once per clone, and it covers every worktree:

```bash
sh .githooks/install.sh
```

## Project layout

```
server/            FastAPI backend + analytics engine
  fbb/             engine (no web deps): projections, lineup optimiser, strength, trades, valuation
    matchup_sim.py Monte Carlo matchup simulator (boxscore.py plays out each player's games)
    uncertainty.py how sure a change is: the seven grades, the chance it helps, the 80% range
    rosters.py     who a team plays with for the rest of the season; keeps streamers out of it
    breakout.py    breakout candidates: who is likely to take a big step up this season
    connectors/    espn, file import, demo, flaim (MCP, not working)
    ml/            feature builder + LightGBM wrapper
  app/             API: auth, leagues, invites, analysis, trades, realtime, scheduler, AI assistant
  engine.py        desktop engine entry point (PyInstaller: courtside-engine.spec)
  scripts/         data and model (build_history, fetch_game_logs, fetch_tracking, train_model, train_breakout,
                   xfp_report), backtests (names starting backtest_), AWS (push_tracking_s3, and the
                   daily check: daily_sims, daily_lambda, sims_lambda), seed_dev
  data/history/    player-season dataset 2017-18 → today (from ESPN)
  data/model/      trained models + metrics.json (the backtest in the README)
  tests/           engine unit tests + end-to-end API test; golden/ holds saved readings of two made-up leagues
                   (test_golden.py fails when any of them moves and says how to save new ones)
web/               React + TypeScript + Vite client (also the desktop UI)
game-predictor/    a separate program: NBA game win odds, scores and lineup what-ifs (its own README and environment);
                   .github/workflows/game-predictions.yml publishes its picks for the NBA games panel on Overview
desktop/           Electron shell; starts the bundled engine; installers in desktop/release
cloudflare/ai-proxy/  Worker + D1 that holds the OpenAI key and meters AI calls for the desktop app, and
                   carries league admins' trade rulings and the league's votes between desktop apps
docs/              methodology, API, user guide, admin guide, connectors, deploying, AWS
```

## Desktop app

```bash
cd web && npm install
cd ../desktop
npm install
npm start
```
`npm start` builds the web app and opens it in Electron. Release builds bundle the engine (`server/engine.py`, frozen with PyInstaller) and start it on `127.0.0.1` with the database in the user's app-data folder, so the app works with nothing else installed and signs its one local user in automatically.

Without a bundled engine (plain `npm start` before `npm run build:engine`), the app connects to a Courtside server instead: `COURTSIDE_SERVER`, or `http://localhost:8000`.

### Building the installers

`npm run build:engine` needs PyInstaller in `server/.venv` (`pip install pyinstaller`). The release workflow pins the version, and on Windows compiles PyInstaller's starter program itself: the ready-made one is in so much malware that some virus scanners distrust any app with it.

- **Windows:** `npm run dist:win` → `desktop/release/Courtside-Setup-<version>.exe` (builds and self-tests the engine first).
- **macOS:** `npm run dist:mac` on a Mac → `Courtside-<version>-mac-arm64.zip`, ad-hoc signed by `desktop/scripts/sign-mac.js` (an electron-builder `afterPack` hook: electron-builder 25 skips signing for `"identity": "-"`, so releases up to 0.6.4 had no real signature and macOS called them "damaged"). The release workflow checks the signature on the shipped zip. Without an Apple Developer ID, friends approve it once: the release notes walk through moving it to Applications and clearing the download flag (`xattr -cr /Applications/Courtside.app`) or using System Settings > Privacy & Security > Open Anyway.

### Signing the Windows app

"Windows protected your PC" is SmartScreen, which goes by how well Windows knows a program, not by a virus scan. (The release workflow scans every build with Microsoft Defender and stops if it finds anything.) An unsigned app starts from nothing with each version. A signed one builds its reputation under the certificate, so the warning fades as people install it: [Microsoft says](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation) to expect several weeks and hundreds of installs, and that EV certificates no longer skip this. A certificate you make yourself doesn't help, because nobody else's computer trusts it.

The workflow signs the installer and every program in the app once it has a signing account to use:

1. Set up [Artifact Signing](https://learn.microsoft.com/en-us/azure/artifact-signing/quickstart), Microsoft's signing service (from $9.99 a month), with a **Public Trust** certificate profile. It needs a paid Azure subscription. Individuals have to be in the US or Canada and prove who they are, which can take up to 30 business days, and the signature shows everyone their legal name.
2. In Microsoft Entra ID, register an app, make it a client secret, and give the app the **Artifact Signing Certificate Profile Signer** role on the signing account.
3. Add six repository secrets (**Settings > Secrets and variables > Actions**):

   | Secret | What it is |
   |---|---|
   | `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET` | The registered app's directory ID, its own ID and its client secret |
   | `SIGNING_ENDPOINT` | The signing service's address in the account's region, like `https://eus.codesigning.azure.net` |
   | `SIGNING_ACCOUNT`, `SIGNING_PROFILE` | The names of the signing account and the certificate profile |
4. Run the release workflow with `-f publish=false`. **Check the Windows app's signatures** fails unless every program is signed and timestamped.

After that every release is signed, and installed apps update to it as usual. Client secrets run out after two years at most, and then the build fails until there's a new one.

To try all this without an account, run the workflow with `-f rehearse_signing=true`. It signs with a throwaway certificate that only the build machine trusts, and never publishes.

### The Microsoft Store

People who install from the Store never see "Windows protected your PC", because Microsoft signs those copies itself. The release workflow packs the Windows app for the Store too (`npm run dist:store`, after `dist:win`), and the run keeps the package as the artifact **Microsoft-Store**. It isn't part of the GitHub release, since Windows won't install it until the Store has signed it.

How a Store copy differs (`process.windowsStore` in `desktop/main.js`):

- **Data:** it lives in `%LOCALAPPDATA%\Packages\<package>\LocalState\Courtside`, which Windows deletes on uninstall. The first launch copies the leagues from `%APPDATA%\Courtside` if a downloaded copy left some there. After that the two are separate. `desktop/store-data.js` explains why.
- **Updates:** the Store installs them. The app never checks GitHub, and **Check for updates…** opens the Store.

`desktop/scripts/test-store.ps1` checks the data folder, the copying and that the app doesn't look for updates itself on each build, with a throwaway certificate, because Windows only installs signed packages. If the Store's steps fail, a practice build fails with them, but a release still goes out on GitHub, without a **Microsoft-Store** artifact.

**The first submission** has to be made by hand in [Partner Center](https://partner.microsoft.com/dashboard):

1. [Open an individual developer account](https://learn.microsoft.com/en-us/windows/apps/publish/partner-center/open-a-developer-account). It's free, and needs a government ID and a selfie.
2. Reserve the app's name. A name that isn't used within three months is released.
3. Copy the three values under **Product identity** into `IDENTITY` in `desktop/scripts/store.js`. They aren't secret. Set `SUPPORT_EMAIL` in `web/src/lib/support.ts` too. Until then builds carry a practice identity, which the Store refuses.
4. Run the release workflow, download **Microsoft-Store**, and upload its `.appx`. [STORE_LISTING.md](STORE_LISTING.md) has the text for every page of the form.

**Each release after that** needs the new `.appx` uploaded as an update. Certification can take three business days, so Store copies run behind the GitHub ones: don't change the AI Worker's client token before the Store has the release that carries the new one.

### Releases

- **Cutting one:** bump the version in `desktop/package.json`, then push a matching tag like `v0.2.0`. `.github/workflows/release.yml` builds both, self-tests a real Windows install, and publishes a GitHub release with [these notes](../desktop/release-notes.md) and the update feed (`latest.yml`, `latest-mac.yml`, `.blockmap` files). It refuses a tag that doesn't match `desktop/package.json`.
- **Release notes:** `desktop/release-notes.md` becomes the release page. Each release needs a `## What's new in X.Y.Z` section in the notes, or the app's What's new shows nothing for it. To fix the notes of a published release without rebuilding, run the **Update release notes** workflow from the Actions tab.
- **Checking before merging:** to build and self-test without publishing, run the release workflow with `-f publish=false`.
- **Checking after publishing:** after each published release, `update-test.yml` installs the two releases before it and checks that each updates itself to the new one.

### Auto-update

Installed apps check the newest GitHub release shortly after launch, every 15 minutes, and when the computer wakes up or Courtside comes back to the front after 15+ minutes, so a laptop that mostly sleeps still checks (`electron-updater`). The update downloads in the background; people get an "Update now" prompt, or it installs the next time they close the app.

- **On Windows** electron-updater installs it.
- **On a Mac** the app is only ad-hoc signed, and electron-updater can only install Mac updates signed with an Apple Developer ID, so `desktop/mac-update.js` does it there: it downloads the zip itself (macOS only flags browser downloads, so no `xattr` step), checks it against the SHA-512 in `latest-mac.yml`, unzips it with `ditto`, checks its code signature (0.6.5 and later), and swaps the new app in after Courtside quits. If macOS refuses the swap, the old copy stays and shows the downloaded one in Finder to drag over. The release workflow runs that whole path on the macOS build (`desktop/scripts/test-mac-update.mjs`).
- **What people see:** the top bar shows the installed version and whether it's current; clicking it, or Help > Check for updates…, checks on demand. Logs: `updates.log` next to the engine log.

### Window and What's new

The window has no system title bar. Each page's top bar is the title bar (`-webkit-app-region: drag`). Windows and Linux draw their window buttons over its right end in the theme's colors (`titleBarOverlay`, recolored when the theme changes), and the app menu opens from a ☰ button there. A Mac keeps its traffic lights at the left. The search box is the bar's own. Nothing else is shown in that strip: it drags the window whatever is on top of it, so search results and the player drawer start below the bar and dialogs stop short of it.

The first launch of a new version shows the release notes since the last version opened on that computer, read from `desktop/release-notes.md` (bundled with the app, and the same text as the GitHub release). Help > What's new in Courtside, or the version in the status bar, shows them all.

### Trade rulings and votes between desktop apps

Each copy of the app has its own database, so for ESPN leagues the admin's copy sends rulings through the same Cloudflare Worker as the AI assistant, and every other copy reads them in at most once a minute. The Worker only sees a hash of the league ID and season. The first copy to make a ruling claims the league with a random key only it holds; an admin whose copy came from an invite code (or who moved computer) enters an admin code under **League admin** on the League tab instead. Demo and file leagues keep their rulings on the one computer.

League votes travel the same way, except that any copy can write: each holds a random voter key, and the Worker keeps one vote per key and trade (its hash only) and hands back the count.

More in the [admin guide](ADMIN_GUIDE.md#trade-rulings).

## Phones

The website is fully responsive (the tab strip scrolls and tables scroll inside their panels on phones), and it's installable as a PWA (Add to Home Screen) on iOS and Android. Everything syncs through the server in real time.

## How it reads your league

The ESPN connector talks to ESPN's fantasy API directly. Its field mappings were cross-checked against the open-source [cwendt94/espn-api](https://github.com/cwendt94/espn-api), and it borrows that library's handling of live matchup points and in-progress category totals. It isn't a dependency, because it reads the same endpoints this connector already does.

- **ESPN (recommended).** Paste your league URL or ID. Private leagues also need the `espn_s2` and `SWID` cookies from a logged-in browser (DevTools → Application → Cookies → fantasy.espn.com). They're encrypted at rest and only used to read the league. Your league's real scoring settings, lineup slots, schedule, matchups and acquisition limit are mirrored on every refresh.
- **File import.** CSV (`team, player[, owner, slot]`) or JSON. Rosters come from the file; stats, injuries and the NBA schedule still refresh from ESPN's public data. Details in [CONNECTORS.md](CONNECTORS.md).
- **Flaim (not working).** The repo has an experimental adapter for Flaim's MCP server that can't currently connect a league. See [CONNECTORS.md](CONNECTORS.md#flaim).

## Deploying for your league

The desktop app needs no server. For one shared website, everyone in the league needs to reach one server. The simplest option is the included Dockerfile on any container host (Fly.io, Render, Railway, a VPS):
```bash
docker build -t courtside .
docker run -p 8000:8000 -v courtside-data:/app/server/data/db -e FBB_SECRET_KEY=... -e FBB_PUBLIC_URL=https://your.host courtside
```
Free hosting (Cloud Run + Neon, or Render): see [DEPLOY.md](DEPLOY.md). Hosts that scale to zero stop the built-in refresh scheduler while idle, so `.github/workflows/sync.yml` asks the server to refresh due leagues every 3 hours once `COURTSIDE_URL` and `COURTSIDE_CRON_TOKEN` are set as repository secrets. Environment variables, backups and scaling: [ADMIN_GUIDE.md](ADMIN_GUIDE.md).

## Retraining

```bash
cd server
.venv/Scripts/python -m scripts.build_history     # refresh player seasons + ages from ESPN
.venv/Scripts/python -m scripts.fetch_game_logs   # game logs for the overdispersion estimate
.venv/Scripts/python -m scripts.train_model       # backtest, learn blend weights, save model + metrics
.venv/Scripts/python -m scripts.train_breakout    # breakout model: backtest against ESPN's projected gains, save model + metrics
.venv/Scripts/python -m scripts.fetch_tracking    # NBA.com shots + tracking (home connection; NBA.com blocks cloud hosts)
.venv/Scripts/python -m scripts.backtest_xfp      # shot model, xFP weights and established rates -> xfp_model.joblib
.venv/Scripts/python -m scripts.xfp_report        # this season's luck board: who is running hot or cold
```
The server hot-reloads the model when the file changes. Set `FBB_RETRAIN_ENABLED=true` to retrain weekly.

## AWS (optional)

The NBA.com tracking cache and the xFP model also live in a private, versioned S3 bucket in the `courtside` AWS project (`us-east-2`). After `fetch_tracking`:
```bash
cd server
.venv/Scripts/python -m pip install -r requirements-dev.txt   # once: boto3[crt]
aws login --profile courtside                                 # when the 12-hour session has lapsed
.venv/Scripts/python -m scripts.push_tracking_s3              # sends only changed files; --dry-run to preview
```
The same bucket feeds xFP (Courtside 0.5.0): a daily task on the home PC runs `push_tracking_s3 --live`, which publishes this season's tracking file to the bucket's `public/` folder, and every app downloads it through CloudFront (`https://d3n5zp4ghqw542.cloudfront.net`) before asking NBA.com itself. Set `FBB_TRACKING_URL=""` to skip it.

AWS also runs the simulator's accuracy check: at 7:30 AM and 6:30 PM Eastern, EventBridge Scheduler starts a Lambda function that replays the season so far against real games.

[AWS.md](AWS.md) covers what's in the bucket and how it's locked down, the daily feed and its scheduled task, the Lambda sims and what everything costs, why the AI assistant stays on OpenAI rather than Amazon Bedrock, and which AWS services would be overkill here.
