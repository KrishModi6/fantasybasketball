# web: the screens

React, TypeScript and Vite. The same build is the website and the desktop app's window.
Paths are from this folder; ones starting with `server/`, `docs/` or `desktop/` are from the top of the repo.

## Pages

| Page | File in `src/pages/` | Also uses | Test in `src/test/` |
|---|---|---|---|
| Overview | `OverviewPage.tsx` | `src/components/GamesPanel.tsx` (NBA games) | `games.test.tsx`, `moves.test.tsx` |
| Rankings | `RankingsPage.tsx` | `src/components/charts.tsx` | `rankings.test.tsx` |
| Team, lineup, Improve | `TeamPage.tsx` | `src/components/charts.tsx` | `moves.test.tsx` |
| Players | `PlayersPage.tsx` | `src/components/PlayerDrawer.tsx` | `components.test.tsx`, `teammates.test.tsx` |
| Breakouts | `BreakoutsPage.tsx` | | `breakouts.test.tsx` |
| Trades | `TradesPage.tsx` (1,069 lines) | `src/components/Rulings.tsx`, `src/components/Votes.tsx` | `trades.test.tsx`, `tradeResult.test.tsx`, `votes.test.tsx` |
| Matchups | `MatchupsPage.tsx` | `src/components/charts.tsx` | `matchups.test.tsx` |
| Assistant | `AssistantPage.tsx`, `AssistantPage.css` | `src/lib/ai.ts`, `src/lib/assistantHistory.ts`, `src/components/Markdown.tsx` | `assistant.test.tsx`, `markdown.test.tsx` |
| League tab | `LeagueHubPage.tsx` | `src/components/Invite.tsx`, `src/components/Rulings.tsx` | `scoringNotice.test.tsx` |
| Admin | `AdminPage.tsx` | `src/components/Rulings.tsx` | `rulings.test.tsx` |
| League list, connect, import | `LeaguesPage.tsx` | `src/lib/nav.ts` | |
| Sign in, join | `AuthPage.tsx`, `JoinPage.tsx` | `src/lib/auth.tsx` | |
| Methodology, Glossary | `MethodologyPage.tsx`, `GlossaryPage.tsx` | `src/lib/glossary.ts` | |

Other tests: `categoryLeague.test.tsx` (category leagues on any page), `search.test.tsx`, `refresh.test.tsx` (live updates),
`version.test.tsx` and `whatsnew.test.tsx` (updates), `titlebar.test.ts`, `format.test.ts`.

## Everything else

| Job | Start with |
|---|---|
| Routes | `src/App.tsx` |
| Top bar, tabs, theme button | `src/components/Layout.tsx` |
| Buttons, tables, panels, dialogs, sorting | `src/components/ui.tsx` (reuse these before making new ones) |
| Search (`/` or Ctrl+K) | `src/components/Search.tsx` |
| A call to the API | `src/lib/queries.ts`, then `src/lib/api.ts` |
| The JSON the API sends | `src/lib/types.ts` (search for the name) |
| A stat's plain-English meaning | `src/lib/glossary.ts`, shown with `<Term>` |
| Numbers, dates and names on screen | `src/lib/format.ts` |
| Live updates and refreshes | `src/lib/realtime.ts` |
| Short pop-up messages | `src/lib/toast.tsx` |
| Updates and What's new in the desktop app | `src/components/UpdatePopup.tsx`, `src/components/VersionBadge.tsx`, `src/components/WhatsNew.tsx` |
| Desktop title bar | `src/lib/desktop.ts`, and the "application chrome" part of `src/styles.css` |
| Colours and spacing | the variables at the top of `src/styles.css` |

## Skip

- `src/styles.css` in full (1,778 lines): its parts have headings like `/* ---------- tables ---------- */`. Search
  for the heading or the class.
- `package-lock.json`, `dist/`, `node_modules/`.
- The server, unless the number itself is wrong. Then start at `server/app/CONTEXT.md`.

## Check your work

- `npx tsc -b`, then `npx vitest run` (add a file name to run one). A fresh Git worktree needs `npm ci` first.
- Colours come from variables so light and dark both work. Look at a narrow window too.
- A new stat needs an entry in `src/lib/glossary.ts`.
- No em dashes in words people read.
