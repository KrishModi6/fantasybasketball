# Courtside: notes for Claude

Courtside is a free Windows and Mac app for ESPN fantasy basketball. It plays out the rest of a season to show whether
a trade or pickup helps. A Python engine and API do the math, React draws the screens, and Electron packages both.

**Before you work in a folder, read its CONTEXT.md if it has one, and start with the files it lists for the job. If the
job isn't listed, search for it, then add it to the table.** When you move or rename a file, fix the CONTEXT.md that
names it.

## Which folder to open

| Job | Folder |
|---|---|
| Projections, injuries, trades, matchup odds, rankings, waivers, reading ESPN | `server/fbb/` |
| API routes, league refresh, rulings, votes, the assistant, the database | `server/app/` |
| Backtests, retraining, the AWS daily sims, running the server tests | `server/` |
| Pages, components, styles, wording on screen | `web/` |
| Installers, self-update, signing, releases, GitHub workflows | `desktop/` |
| AI limits, and sharing rulings and votes between apps | `cloudflare/ai-proxy/` |
| Who wins NBA games | `game-predictor/` |
| How something works, or which doc to update | `docs/` |
| The shared website (`Dockerfile`, `render.yaml`) | start at `docs/DEPLOY.md` |
| The check that stops private data being committed | `.githooks/` |

## Mac app: always check the code signature

Every Mac release must ship with a valid ad-hoc code signature. Without one, macOS says
**"Courtside is damaged and can't be opened"**, the self-updater's new copy won't open, and friends have
to download the app again and run `xattr -cr` in Terminal. This happened with every release up to 0.6.4.

- electron-builder 25 does **not** ad-hoc sign for `"identity": "-"` (it looks for a keychain certificate
  named "-", finds none and quietly skips). Keep `"identity": null` in `desktop/package.json` and let
  `desktop/scripts/sign-mac.js` (the `afterPack` hook) do the signing.
- Never remove or bypass the hook, the "Check the Mac app's code signature" step in
  `.github/workflows/release.yml`, or the `codesign --verify` check in `desktop/mac-update.js` `stage()`.
- Whenever a change touches `desktop/` packaging, Electron or electron-builder versions, `extraResources`,
  the PyInstaller engine (`server/courtside-engine.spec`), or anything else that ends up inside
  `Courtside.app`: run the release workflow with `publish=false` on the branch and confirm the Mac job's
  signature step prints `Signature=adhoc` and `valid on disk` before merging.
- To check a published release from Linux: download `Courtside-<version>-mac-arm64.zip`, unzip it and make
  sure `Courtside.app/Contents/_CodeSignature/CodeResources` exists. If it's missing, the release is broken.
- CI runners don't enforce Gatekeeper the way a friend's Mac does, so a green update test alone doesn't
  prove a Mac will open the app. The signature check is what catches this.

## Releases

- Bump `desktop/package.json` (and the two version fields at the top of `desktop/package-lock.json`) for
  every release, and add a `## What's new in X.Y.Z` section at the top of `desktop/release-notes.md` (the
  previous one becomes `## In X.Y.Z`).
- Publishing is pushing the tag `vX.Y.Z` on main after the PR merges. `update-test.yml` then checks that
  the two previous releases update themselves to it on Mac and Windows.

## Writing style

- No em dashes in anything written for the user: release notes, docs, comments, commit messages, replies.
