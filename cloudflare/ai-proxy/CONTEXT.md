# cloudflare/ai-proxy: the shared service

One small Cloudflare Worker with a D1 database. It holds the OpenAI key and limits how much the assistant can be used,
and it carries admin trade rulings and league votes between desktop apps.
Paths are from this folder; ones starting with `server/`, `docs/` or `.github/` are from the top of the repo.

## Which files to read

| Job | Start with | Then, if needed |
|---|---|---|
| AI limits, or which model answers | `wrangler.toml` (`[vars]`) | `src/worker.mjs` (`limits`, `reserveModel`) |
| What an AI request may contain | `src/worker.mjs` (`validateRequest`) | `server/app/services/ai.py` |
| Shared trade rulings | `src/worker.mjs` (`handleRulings`, `validateRuling`) | `server/app/services/rulings_share.py` |
| League votes | `src/worker.mjs` (`handleVotes`, `validateVote`) | `server/app/services/votes.py` |
| Tables | `schema.sql` | |
| First-time setup, or a new client token | `setup.mjs` | `docs/AI.md`, "Set up" |

`src/worker.mjs` is the whole service. `docs/AI.md` explains where the key lives and why.

## Skip

- The rest of the repo, when the change is only in the Worker.
- `.wrangler/` and `node_modules/`.

## Good to know

- Apps people already have keep calling this, so old requests must keep working. Deploy the Worker before releasing an
  app that needs the change.
- Running `setup.mjs` again makes a new client token, and the app then needs a new release to match.
- `OPENAI_API_KEY` and `CLIENT_TOKEN` are Worker secrets. They never go in a file, and never print them.
- Limits count calls to the model. One question usually makes 2 to 4.
- Deploying changes the live service for everyone at once.

## Check your work

`npm test` in this folder runs `test/worker.test.mjs`. For changes to rulings or votes, also run
`server/tests/test_rulings.py`.
