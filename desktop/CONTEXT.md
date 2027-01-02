# desktop: the Windows and Mac app, and releases

An Electron window around the web build. It starts the Python engine on this computer and updates itself from GitHub
releases. Paths are from this folder; ones starting with `.github/`, `server/`, `web/`, `docs/` or `cloudflare/` are
from the top of the repo.

**Read the Mac signature and release rules in the top-level `CLAUDE.md` first.** They apply to everything here.

## Which files to read

| Job | Start with | Then, if needed |
|---|---|---|
| The window, menus, starting the engine | `main.js` (search for the function) | `preload.js` |
| The engine doesn't start | `main.js` (`startEngine`, `engineCrashed`) | `server/engine.py` |
| Updates: checking and prompting | `main.js` (`setupUpdates`) | `web/src/components/UpdatePopup.tsx` |
| Updates: installing on a Mac | `mac-update.js` | `scripts/test-mac-update.mjs` |
| What goes inside the app | `package.json` (`build`) | `server/courtside-engine.spec`, `scripts/build-engine.mjs`, `scripts/copy-web.mjs` |
| Mac signature | `scripts/sign-mac.js` | `.github/workflows/release.yml` |
| Windows signature | `scripts/sign-win.js` | `docs/DEVELOPMENT.md`, "Signing the Windows app" |
| App icons | `scripts/make_icons.py` | |
| Cut a release | "Releases" in `CLAUDE.md` | `docs/DEVELOPMENT.md`, "Releases" |
| Write release notes | the top section of `release-notes.md` | |

## GitHub workflows (in `.github/workflows/`)

| File | What it does | Runs |
|---|---|---|
| `release.yml` | Builds, self-tests and publishes the app | On a `v*` tag, or by hand (`publish=false` only builds) |
| `update-test.yml` | Checks that older releases update themselves | After each release, or by hand |
| `update-sims.yml` | Gives the AWS sims the release's code | On a `v*` tag, or by hand |
| `release-notes.yml` | Replaces a published release's notes | By hand |
| `game-predictions.yml` | Publishes NBA game predictions | Several times a day |
| `sync.yml` | Refreshes leagues on a shared website | Every 3 hours |

Nothing runs the tests on a pull request, so run them yourself. Each folder's `CONTEXT.md` says how.

## Skip

- `release-notes.md` below the newest section (about 15,000 tokens in all).
- `package-lock.json`, except the two version fields at the top when you cut a release.
- `web-dist/`, `release/`, `node_modules/`: built files.

## Good to know

- Only the files listed under `build.files` in `package.json` are packed, so this note isn't. Anything new the app
  needs has to be added there.
- `release-notes.md` is the release page and the app's What's new, so its `## What's new in X.Y.Z` heading matters.
- `ai-config.json` exists only in release builds and holds a token. Never commit it.
