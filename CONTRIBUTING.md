# Contributing to Courtside

Bug reports, ideas, docs fixes and code are all welcome. You don't need an ESPN league to help: the built-in demo league works without one.

- **Found a bug or have an idea?** [Open an issue](https://github.com/KrishModi6/fantasybasketball/issues/new/choose).
- **Want to fix something small?** Pick one of the [good first issues](#good-first-issues) and send a pull request.
- **Planning something bigger?** Open an issue first, so nobody does the work twice.

## Set up

You need Git, Python 3.11 or 3.12, and Node 22.12 or newer. On a Mac, run `brew install libomp` first.

```bash
git clone https://github.com/KrishModi6/fantasybasketball.git
cd fantasybasketball/server
py -3.12 -m venv .venv        # macOS and Linux: python3.12 -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
cd ../web
npm ci
```

On macOS and Linux, use `.venv/bin/python` wherever this page says `.venv/Scripts/python`.

Then run two terminals. Your changes show up as you save.

```bash
# terminal 1
cd server
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
```
```bash
# terminal 2
cd web
npm run dev
```

Open http://localhost:5173, create an account and choose **Demo league**. [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) has the project layout, the desktop app and the rest.

## Tests

Nothing runs the tests on pull requests yet (that's one of the issues below), so please run the ones for the part you changed:

| You changed | In this folder | Run |
|---|---|---|
| The engine or the API | `server/` | `.venv/Scripts/python -m pytest` |
| The screens | `web/` | `npx tsc -b`, then `npx vitest run` |
| The assistant and rulings service | `cloudflare/ai-proxy/` | `npm test` |
| How the desktop engine starts | `server/` | `.venv/Scripts/python engine.py --self-test` |

The server tests take a few minutes. To run only some, add a file and a word, such as `tests/test_engine.py -k trade`. The tests in `test_api.py` download ESPN's player list; without internet, skip them by adding `-m "not network"`.

## Code style

There's no formatter or linter. Match the file you're in.

- **Keep it small.** Change what the fix needs and leave the rest alone.
- **Python:** type hints, and a docstring that says what a function is for. Lines run to about 120 characters. The engine in `server/fbb/` never imports from the server in `server/app/`.
- **TypeScript:** strict mode. Reuse the pieces in `web/src/components/ui.tsx`, and take colours from the variables at the top of `web/src/styles.css`, so light and dark both work. Check a narrow window too.
- **Numbers need proof.** If you change how a number is worked out, show with a backtest (`server/scripts/backtest_*.py`) that it got more accurate, and update [docs/METHODOLOGY.md](docs/METHODOLOGY.md).
- **Words people read:** short and plain, with no em dashes. A new stat needs an entry in `web/src/lib/glossary.ts`, shown with `<Term>`, so anyone can see what it means.
- **Tests:** a bug fix comes with a test that fails without it. If `tests/test_golden.py` fails, a number moved in one of its two made-up leagues. When your change was meant to move it, the top of that file says how to save the new numbers.
- **Never commit** ESPN cookies, API keys, `.env` files or your database.

## Good first issues

All of these were checked against the code on 23 Dec 2026. Say in an issue that you're taking one before you start.

1. **Sort and search the Breakouts list.** The table can't be sorted or searched by name.
   - Files: `web/src/pages/BreakoutsPage.tsx`, with `useSort` from `web/src/components/ui.tsx` (the Team page already uses it).
   - Done when: clicking a number column sorts by it, a name box narrows the list, and `web/src/test/breakouts.test.tsx` covers both.
2. **Show more than 200 players.** The Players page stops at 200 and has no way to see the rest.
   - Files: `web/src/pages/PlayersPage.tsx`. The API already allows up to 700.
   - Done when: a **Show all** button appears if more players match, the count stays right, and there's a test.
3. **Download the Players table as a CSV file.** There's no way to get the numbers into a spreadsheet.
   - Files: `web/src/pages/PlayersPage.tsx`, with a small helper in `web/src/lib/format.ts`.
   - Done when: a button saves what the table shows, filters included, and names with commas or accents open correctly in a spreadsheet. Test the helper in `web/src/test/format.test.ts`.
4. **Follow the computer's light or dark setting.** Courtside always opens dark until you press the theme button.
   - Files: the script in `web/index.html`.
   - Done when: with nothing saved, it opens light on a computer set to light, and a theme picked with the button always wins.
5. **Keep the Tab key inside an open window.** With a dialog or the player panel open, Tab wanders off into the page behind it. This matters most to people who use a keyboard or a screen reader.
   - Files: `Dialog` in `web/src/components/ui.tsx`, and `web/src/components/PlayerDrawer.tsx`.
   - Done when: Tab and Shift+Tab stay inside, Escape still closes it and puts the focus back, and there's a test for both.
6. **Search the Glossary.** It's a long page with no way to filter it.
   - Files: `web/src/pages/GlossaryPage.tsx`.
   - Done when: typing narrows the terms and definitions, empty sections disappear, and there's a test.
7. **Accept more column names in a CSV import.** A file with `Team Name` and `Player Name` is refused, because only `team` and `player` are accepted.
   - Files: `parse_upload` in `server/fbb/connectors/fileimport.py`, its test in `server/tests/test_engine.py`, and `docs/CONNECTORS.md`.
   - Done when: common spellings import the same way as `team` and `player`, and a file with no usable columns still gets a clear message.
8. **Run the tests on every pull request.**
   - Files: a new `.github/workflows/test.yml`. `release.yml` shows how the project sets up Python and Node.
   - Done when: a pull request runs `pytest` on Python 3.12, and `npx tsc -b` and `npx vitest run` on Node 22, and all three pass on `main`.

Bigger jobs, if you want one: a connector that reads **Sleeper** leagues ([how connectors work](docs/CONNECTORS.md#adding-a-connector)), or a **Linux** build in the release workflow (`desktop/package.json` already has a Linux target, but releases only build Windows and Mac).

## Pull requests

- One change per pull request, with a title that says what it does.
- Say what you tested. If it changes a screen, add a picture of before and after.
- Leave the version number and the release notes alone. They're updated at release time.
- By sending a pull request, you agree to release your work under the [MIT License](LICENSE).
