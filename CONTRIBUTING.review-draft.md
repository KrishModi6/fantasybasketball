# Contributing to Courtside

Thanks for helping improve Courtside. Search existing issues first; for substantial changes, propose an approach in an issue. Create a focused branch, add regression tests, and update documentation when behavior changes. See the README for setup and project layout.

Run the relevant checks described in the README. For the web app, use `npm test`, `npm run typecheck` and `npm run build` in `web/`; for the server, run `.venv/Scripts/python -m pytest` in `server/` (use `.venv/bin/python` on macOS/Linux); for desktop, run `npm test` in `desktop/`.

In a pull request, explain the problem, change, checks and any skipped tests; include screenshots for UI changes. Never commit credentials, local databases, private league exports or personal information. Use demo or synthetic data in examples and screenshots. Report security-sensitive details privately to the maintainer rather than in a public issue.