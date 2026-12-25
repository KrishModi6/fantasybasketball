# Courtside on AWS

Status (2026-11-01): **built**: the S3 bucket and uploader, the daily tracking feed behind xFP (S3 +
CloudFront, Courtside 0.5.0), a cost budget, and Lambda sims: the simulator backtest and its daily
check on this season, which runs entirely on AWS since 2026-11-01 (section 4). Bedrock was evaluated
and not adopted. Everything else here is a record of the decision.

The repo is public, so the project's account ID is written `<account-id>` here. The uploader looks
it up at runtime.

## Where things stand

- AWS project `<account-id>`, CLI profile `courtside`, selected Region `us-east-2`.
- Free plan: $100 in credits, plan ends 2027-04-30. On the free plan the project closes on its own when
  the credits run out or on that date, whichever comes first, and its data is deleted 90 days later
  unless you upgrade to the paid plan. 2027-04-30 is mid fantasy season, so nothing friends rely on
  during the season should depend on this project alone. The home machine and git stay the source of
  truth for everything below.

## 1. S3 bucket for tracking data and models (built)

One private bucket: `courtside-<account-id>-us-east-2-an`. It's in the account-regional namespace,
which reserves that name for this project and Region, so nobody else can take it.

Contents mirror `server/data/`:

| Local file | S3 key |
|---|---|
| `server/data/cache/nba/shots_<season>.json.gz` | `cache/nba/shots_<season>.json.gz` |
| `server/data/cache/nba/dash_<season>_<tag>.json` | `cache/nba/dash_<season>_<tag>.json` |
| `server/data/model/xfp_model.joblib`, `xfp_metrics.json` | `model/xfp_model.joblib`, `model/xfp_metrics.json` |

Left out: `live_<season>.json`, a six-hour cache the app rebuilds on every sync (mirroring it would
only pile up versions), and `history/nba_ids.json`, which is already in git.

Settings, in the order they're applied:

1. **Create** the bucket in `us-east-2` in the account-regional namespace.
2. **Block Public Access** stays on and **ACLs** stay disabled. Both are S3 defaults for new buckets;
   I check them and change nothing.
3. **Versioning** is on, so a bad fetch can't silently overwrite a good season file. Old versions can
   be restored.
4. **Lifecycle rule**: noncurrent versions are deleted after 30 days (the newest 3 are kept) and
   unfinished multipart uploads are aborted after 7 days. This caps what versioning can cost.
5. **Default encryption**: SSE-S3 with S3 Bucket Keys, with SSE-C blocked. There's no KMS key. The
   data is public NBA stats, and a customer-managed key would add $1/month plus key-policy work for no
   real gain.
6. **Bucket policy** denies every request that doesn't use HTTPS.
7. **ABAC** is on (tag-based access later; free). The bucket is tagged `project=courtside`.
8. **Access logging**: option A below with no KMS key, and no S3 Tables copy.

**Uploader**: `server/scripts/push_tracking_s3.py`, run at home right after `fetch_tracking.py`.
stats.nba.com blocks cloud IPs, so ingest stays on the home machine. Run by hand, the uploader uses
the `courtside` profile from `aws login`: short-lived credentials, with no access keys on disk (the
daily task in 1b has its own key, which can only write the public file). It
compares each file's SHA-256 with the copy in S3 and uploads only the files that changed, so new
versions appear only when the data really changed.

**Monthly cost**

| Item | Estimate |
|---|---|
| Storage: ~21 MB now, ~0.1 GB with 30 days of old versions in season, at $0.023/GB | $0.003 |
| Requests: ~35 HEADs plus a few PUTs per run, run daily | < $0.01 |
| Data transfer in | free |
| **Total** | **≈ $0.01** |

**Access logging options**

| Option | Cost here | Notes |
|---|---|---|
| A. Server access logs to CloudWatch Logs, 90-day retention (what the AWS S3 security skill recommends) | ≈ $0.00 | Searchable in Logs Insights. The skill also wants a KMS key on the log group, which adds $1.00/month. |
| B. Server access logs to a second S3 bucket | ≈ $0.00 | One more bucket to manage; raw log files. |
| C. CloudTrail data events | ≈ $0.00 | Needs a trail plus its own bucket. Best "who did what" detail. |
| None | $0 | CloudTrail event history still records bucket setting changes for 90 days at no cost. |

**Cost budget** (created 2026-10-30): `courtside-monthly`, $35 a month of real usage since 2026-11-14
(it was $5, then $25 earlier that day). The daily check spends about $55 a month after Lambda's free
allowance until 2027-02-01, so both emails come from it (around days 11 and 20). From February it
spends about $25: the 50% email arrives around day 23, and a 100% one means something else is spending. Credits and refunds are excluded, so it doesn't sit at $0. It emails
the project owner when actual spend passes 50% and 100% and when the month is forecast to pass 100%. Budgets that only alert are free. Created
through the API, so it may not have counted toward the "set up a budget" $20 credit activity.

**Running it**

```bash
cd server
pip install -r requirements-dev.txt          # once: boto3[crt]
aws login --profile courtside                # when the 12-hour session has lapsed
python -m scripts.fetch_tracking             # home connection only
python -m scripts.push_tracking_s3           # add --dry-run to preview
python -m scripts.push_tracking_s3 --live    # the daily feed (1b); the scheduled task runs this
```

First upload (2026-10-29): 34 files, 21.6 MB. A second run uploaded nothing.

## 1b. Daily tracking feed for xFP (built, Courtside 0.5.0)

xFP needs this season's NBA.com tracking (every shot, plus the passing, rebounding and hustle
dashboards). Before 0.5.0 every app fetched it from stats.nba.com on its own syncs, and hosts NBA.com
won't answer (the Render server, GitHub Actions) got no xFP. Now one machine fetches it once a day and
everyone reads that copy:

```
home PC, daily task ──► NBA.com ──► s3://<bucket>/public/live_<season>.json.gz ──► CloudFront ──► every app
```

- **Publisher**: `python -m scripts.push_tracking_s3 --live` brings `live_<season>.json` up to date
  from NBA.com (only the days it lacks) and uploads it gzipped to `public/` with
  `Cache-Control: max-age=600`. It refuses to publish anything older than yesterday (US Eastern).
  A scheduled task on the home PC runs it every morning (below).
- **CloudFront** distribution `https://d3n5zp4ghqw542.cloudfront.net` serves only the bucket's
  `public/` folder: an origin access control signs CloudFront's requests, and the bucket policy lets
  that one distribution (`AWS:SourceArn` plus `AWS:SourceAccount`) `GetObject` on `public/*`. Block
  Public Access stays on and the bucket isn't public; a direct S3 request or any path outside
  `public/` gets 403. HTTP redirects to HTTPS; the managed CachingOptimized and SecurityHeaders
  policies; price class 100 (North America and Europe edges).
- **Apps** (`fbb.xfp.refresh_live`, `FBB_TRACKING_URL` to change or `""` to turn it off) download the
  file before asking NBA.com. Its ETag makes the later checks 304s with no body. When the file covers
  yesterday NBA.com isn't asked at all; when it's a day behind, the app fetches only the missing day
  from NBA.com; when neither answers, it uses the newest copy it has.
- The file is public to anyone with the URL. It holds NBA.com box-score and tracking numbers only:
  no league, roster or personal data.

**Cost**: CloudFront's always-free tier is 1 TB and 10M requests a month. The file is about 0.2 MB now
and maybe 3 MB by April; a dozen apps checking every few hours is well under 1% of the free tier.
Access logs go to CloudWatch Logs in us-east-1 (CloudFront is global; its logs can't go to us-east-2),
kept 90 days, a few cents at most.

**Not added**: an AWS WAF web ACL with a rate limit. It costs about $6 a month (more than the whole
budget) to protect a cached static file; the budget email is the tripwire instead. CloudFront's
flat-rate Free plan bundles WAF at $0 if you want it later (console only).

**The daily task** (installed 2026-10-30 on the home PC), all in `C:\Users\Krish\.courtside-publisher`:

| Piece | Where |
|---|---|
| Scheduled task | `Courtside tracking publisher`, daily 07:00, wakes the PC from sleep (WakeToRun, since 2026-11-01), runs late if the PC was off (StartWhenAvailable), only while you're signed in to Windows. It starts `publish-tracking.pyw` with the main checkout's `server\.venv\Scripts\pythonw.exe`, so no console window opens |
| Wrapper | `publish-tracking.cmd`: updates the checkout to `origin/main`, then runs the publisher with the `courtside-publisher` profile (below). Run it by hand to publish now |
| Checkout | `publisher\`, a detached `git worktree` of this repo pinned to `origin/main` |
| Python | the main checkout's `server\.venv` (has `requirements-dev.txt`) |
| Cache | `publisher-cache\` (`FBB_CACHE_DIR`) |
| Log | `publish.log` |
| Key rotation reminder | Scheduled task `Courtside publisher key rotation reminder`: once, 2027-01-29 09:00 (late if the PC was off), deletes itself after 2027-04-30 |

Not under `%LOCALAPPDATA%`: the Claude desktop app is a packaged app, so files its sessions create
there are redirected into its private storage, where Task Scheduler can't see them.

**Credentials** (since 2026-10-31). The task first used the `aws login` session, but AWS caps that at
12 hours, so every run more than 12 hours after a sign-in failed (first on 2026-10-31). The wrapper
now sets `AWS_PROFILE=courtside-publisher`, the access key of an IAM user that exists only for this
task:

- IAM user `courtside-publisher`, tagged `project=courtside`, with no console password. Its one inline
  policy, `publish-live-tracking`, allows `s3:PutObject` on
  `arn:aws:s3:::courtside-<account-id>-us-east-2-an/public/live_*.json.gz` and nothing else, so it
  can't list or read the bucket or write anywhere else. `sts:GetCallerIdentity`, which finds the
  bucket name, needs no permission.
- The key is in `%USERPROFILE%\.aws\credentials` under `[courtside-publisher]`, and its region is in
  `.aws\config`. Anything running as you can read it. If it leaked, the worst case is a wrong
  `live_<season>.json.gz` until the next daily run replaces it, plus a few cents of storage.
- Not available on this free-plan project without activating advanced features: IAM Identity Center
  (unsupported in the new AWS experience) and IAM Roles Anywhere (short-lived credentials from a
  certificate, AWS's preferred pattern for machines outside AWS; the free plan's SCP doesn't allow
  `rolesanywhere`).
- **Rotate the key every 90 days.** Next: 2027-01-29, when the one-time task `Courtside publisher key
  rotation reminder` pops up a message. Signed in as `courtside`, run `aws iam create-access-key
  --user-name courtside-publisher --profile courtside`, put the new ID and secret in the credentials
  file, run `publish-tracking.cmd` and check that `publish.log` ends in `exit 0`, then
  `aws iam delete-access-key --user-name courtside-publisher --access-key-id <old ID> --profile
  courtside`. A user can hold two keys, so the old one keeps working until the new one is tested.

If the log says the profile has no working access key, the key was deleted, deactivated or mistyped:
make a new one as above. If it stops, apps notice nothing for a day and then fetch from NBA.com
themselves, as before 0.5.0. To stop it: `schtasks /Delete /TN "Courtside tracking publisher" /F`
and `git worktree remove C:\Users\Krish\.courtside-publisher\publisher`; then retire the key with
`aws iam delete-access-key`, `aws iam delete-user-policy --policy-name publish-live-tracking` and
`aws iam delete-user` (each with `--user-name courtside-publisher --profile courtside`), and delete
the reminder task.

**What exists in AWS** (tagged `project=courtside`; Regional resources in `us-east-2`)

| Resource | Name |
|---|---|
| S3 bucket | `courtside-<account-id>-us-east-2-an` |
| CloudWatch log group | `/aws/vendedlogs/s3/courtside-<account-id>-us-east-2-an/S3_SERVER_ACCESS_LOGS` (90-day retention) |
| Log delivery source / destination / delivery | `s3-sal-courtside` → `sal-dest-courtside` |
| CloudFront distribution (global) | `EA87DV0N45QSR`, `d3n5zp4ghqw542.cloudfront.net` |
| CloudFront origin access control | `courtside-public` |
| Bucket policy statement | `AllowCloudFrontReadPublic` (next to `DenyInsecureTransport`) |
| CloudWatch log group (us-east-1) | `/aws/vendedlogs/cloudfront/courtside-public` (90-day retention) |
| Log delivery source / destination / delivery (us-east-1) | `cf-courtside-public` → `cf-dest-courtside` |
| Budget (global) | `courtside-monthly` |
| IAM user (global) | `courtside-publisher`: one access key, inline policy `publish-live-tracking` (1b) |

To remove it all: delete the scheduled tasks and the `courtside-publisher` user (1b) first. Then CloudFront: delete the `cf-` delivery,
destination, source and log group in us-east-1, disable the distribution, wait for it to deploy,
delete it, then delete the origin access control and the `AllowCloudFrontReadPublic` statement. Then
the S3 logging: delete the delivery, then the delivery destination, the delivery source and the log
group. Then empty the bucket, including every object version (versioning keeps them), and delete it.
The budget can go any time. Apps on 0.5.0 keep working without the feed; they fall back to NBA.com.

## 2. Amazon Bedrock for the AI analyst (evaluated; staying on OpenAI)

**Today**: desktop app → Cloudflare Worker `courtside-ai` → OpenAI Responses API with GPT-6 Luna, low
reasoning effort, at most 3,000 output tokens, and `previous_response_id` for follow-up questions.
The Worker's D1 counters show no calls so far today, so the figures below use an assumed usage level.

**Tokens per question (estimate)**: every model call carries about 2,300 tokens of instructions and
13 tool schemas. A typical question makes 3 calls, and each later call carries the earlier tool
results. That comes to about 20,000 input and 1,200 output tokens per question. Prompt caching would
cut the input cost, but these figures leave it out to stay conservative.

| Model and route | $/M input | $/M output | Per question | 720 questions/month* | Worst day at the Worker's 6,000-call cap |
|---|---|---|---|---|---|
| GPT-6 Luna, OpenAI direct (**today**) | 0.10 | 0.50 | $0.0026 | $1.90 | ~$5 |
| GPT-6 Luna on Bedrock (`us.` profile) | 0.11 | 0.55 | $0.0029 | $2.10 | ~$6 |
| Claude Haiku 5.5 on Bedrock (`us.` profile) | 0.11 | 0.55 | $0.0029 | $2.10 | ~$6 |
| Claude Sonnet 5.5 on Bedrock (`us.` profile) | 2.20 | 11.00 | $0.057 | $41 | ~$115 |

\* 12 people asking 2 questions a day for 30 days. Bedrock prices come from the AWS Pricing API for
`us-east-2` on 2026-10-29. OpenAI's come from third-party price listings, because OpenAI's own page
couldn't be read. Claude counts tokens differently, so its per-question figures could be about 20%
off either way.

**Region note**: in `us-east-2`, Bedrock serves these models only through cross-Region inference
profiles. The project's managed SCPs allow the `us.` profiles (us-east-1, us-east-2, us-west-2); a
`global.` profile would be denied.

**Latency**: not measured. A question is 2 to 4 model calls in a row, so the wait comes mostly from
how fast the model writes, times the number of calls; the network matters much less. GPT-6 Luna on
Bedrock is the same model, so expect about the same speed. A five-question benchmark of each route
would cost about a cent if you want real numbers.

**What a switch would take**

- **A. Same model on Bedrock.** In `cloudflare/ai-proxy/src/worker.mjs`, point the upstream at
  `https://bedrock-runtime.us-east-2.amazonaws.com/openai/v1/responses`, change the model to
  `us.openai.gpt-6-luna`, and authenticate with a long-term Bedrock API key (an IAM user credential)
  stored as a Worker secret. Request bodies, tools and `previous_response_id` all stay as they are.
  About 1 to 2 hours, tests included.
- **B. Claude Haiku 5.5.** Use the Converse or Messages API. Neither has `previous_response_id`, so
  the Worker or server would have to keep each conversation's history. Tool schemas and response
  parsing would be rewritten in `server/app/services/ai.py` and `worker.mjs`, and answers would need
  a quality check against Luna. About a day.

**Decision (2026-10-29): keep OpenAI for now.** It costs the same or less, and it keeps long-lived AWS keys
out of Cloudflare. It also means the project closing (credits used up, or 2027-04-30) can't take the
analyst down in the middle of the season. For scale, one heavy day at the Worker's cap on Sonnet 5.5
would use the whole $100. If you upgrade to the paid plan, route A becomes an afternoon's work. Before
trying Claude, run about 20 saved questions through both models and compare the answers.

## 3. Overkill: skip these

| Idea | Why skip it | Rough cost (us-east-2 list price) |
|---|---|---|
| SageMaker training job for xFP | `backtest_xfp.py` trains locally in minutes. A job needs a container, an IAM role and S3 staging, so it's only worth doing to learn SageMaker. | cents per run (ml.m5.large ≈ $0.12/h) |
| SageMaker endpoint for xFP | The model is a 1 MB joblib file loaded inside the server. | always on, ≈ $40+/month even at the smallest size |
| RDS / Aurora | The app uses SQLite at home and Neon when hosted. | db.t4g.micro ≈ $14/month if left running; delete it right after your $20 activity |
| NAT gateway / VPC | Nothing here runs in a VPC. | ≈ $33/month plus data |
| Lambda or EC2 to fetch NBA data | stats.nba.com doesn't answer cloud IPs. | none |
| KMS customer-managed key on the bucket | The data is public stats, and SSE-S3 is enough. | $1/month plus requests |
| Athena / S3 Tables over the shot files | Seven gzipped files that pandas reads in seconds. | per query |
| AWS WAF on the CloudFront distribution | It would rate-limit one cached static file; the budget alert covers runaway use. | ≈ $6/month |

## 4. Lambda sims: the simulator backtest and the daily check (built 2026-10-30/31)

Results: docs/METHODOLOGY.md, "Calibration against real seasons".

`server/scripts/backtest_sims.py` checks the matchup simulator and the season simulation against real
seasons: synthetic 10-team ESPN points leagues on 2023-24 to 2025-26 game logs, with the app's own code
forecasting every week and the real box scores deciding it. One league-season with 17 settings takes
about 6 CPU-minutes, and the study ran 192 of them, so it fans out to Lambda.

**Why Lambda.** Each league is an independent, CPU-only job under 15 minutes that needs only numpy and
pydantic. It runs from a zip with no container, cluster or queue to manage, and you pay only while it
runs. The free plan allows 3,008 MB per function (about 1.7 vCPUs, so two processes per invocation) and
10 at once: about 17 vCPUs, roughly this PC. EC2 on the free plan is limited to 2-vCPU instances,
and AWS Batch or Fargate would add a container image for no gain.

**How it runs.**
1. At home: `python -m scripts.backtest_sims prepare` builds each season's projections and real
   outcomes (`data/cache/sims/inputs_<season>.json.gz`, about 1 MB each, from the game logs cached
   there).
2. Upload the inputs to `sims/inputs/` and the package from `python -m scripts.sims_lambda <zip>` to
   `sims/code/`, then point the function at it (`aws lambda update-function-code`).
3. Send one asynchronous invocation per league, `{"run": "r1", "tasks": [[season, league, 0],
   [season, league, 1]]}`. Lambda queues what it can't run at once. Each writes
   `sims/results/<run>/<season>_<league>_g<group>.json.gz` and skips leagues already there, so
   sending again is safe.
4. `{"run": "r1", "action": "merge"}` writes `sims/merged/<run>.json.gz`. Download it and run
   `python -m scripts.backtest_sims report <file>`.

**The daily check** (`server/scripts/daily_sims.py`). Every day at 7:30 AM and 6:30 PM US Eastern
(the evening run since 2026-11-03), EventBridge Scheduler starts the Lambda function `courtside-daily-prep` (`server/scripts/daily_lambda.py`), which
checks the app as shipped against this season's finished matchup weeks:
1. It rebuilds this season's projections week by week from ESPN's games so far, the same way as for
   past seasons, and uploads them to `sims/inputs/inputs_<season>.json.gz`.
2. `{"action": "report"}` to `courtside-sims` scores every synthetic league played so far through
   those weeks (the pool, `sims/results/daily-<season>-w<weeks>-<version>/`, settings `"app"`) and writes
   `sims/daily/<season>/<day>.json` and `latest.json`: Brier score, log loss and calibration of the
   weekly win odds, how often the 80% ranges held, and the bias of projected scores, overall and week
   by week.
3. It adds a batch of new leagues to the pool: asynchronous invocations of 2 leagues each, numbered on
   from the last league there. They run in the background, Lambda queueing what it can't run at once,
   and the next run's report includes them.
4. The function's log (`/aws/lambda/courtside-daily-prep`) ends with one line of headline numbers.

The batch is sized to a budget (since 2026-11-14): `BUDGET_GBS` = 75,000 GB-seconds a run since
2026-11-28 (37,500 before that, and 25,000 for the first run, 6:30 PM on 2026-11-14), stepping down to
`LATER_BUDGET_GBS` = 37,500 from `STEP_DOWN` (2027-02-01, US Eastern) so the credits last, divided by what a
league costs, `GBS_PER_LEAGUE_WEEK` per finished week (7.3; see Cost), so about 10,300 leagues
a run after week 1 and about 270 by week 19 (on the smaller budget), never fewer than 32. Each league simulates every
matchup with 10,000 draws, as the app does (the study uses 2,000). A pool stops growing at 100,000
leagues, which only week 1's pool reaches. The report reads the pool one file at a time into columns
of numbers (`WeeklyRows` in `backtest_sims.py`), so its memory stays small: 11,530 leagues of week 5
took about 200 MB and under a minute. Until 2026-11-28 it kept every file whole, and 18,746 leagues of
week 4 used 1.4 GB of the 3,008 MB, which is why pools were capped at 20,000.

When a week ends the weeks change, so a new pool starts: that run plays the first 64 leagues, waits for
them, reports, then sends the rest of its batch. Before the first week ends there is nothing to score,
so it stops after step 1. Playoff odds aren't checked until the season is over. `python -m
scripts.daily_sims` still runs the same check from a PC, signed in with `aws login`.

Why a pool: a finished week's projections and box scores don't change and each league's seed is fixed,
so running the same leagues again gives the same numbers. Each run adds leagues no run has played, with
different drafts and rosters, so the report gets steadier through the week. It measures the app more
precisely; it doesn't change the app's odds. The leagues share the same real box scores, so more of
them smooth out the luck of drafts, not of the real weeks. A league that fails is left out; the next run
numbers on from the last league that finished.

**Why it can run on AWS.** Until 2026-11-01 the PC task in 1b ran it after the tracking feed, because
step 1 was assumed to need the home network. It doesn't: it reads only ESPN, and ESPN answers requests
from Lambda (tested 2026-11-01). stats.nba.com doesn't (it timed out from Lambda), so the xFP feed
stays on the PC. Built on AWS, the inputs for 2026-11-01 came out identical to the PC's, number for
number: same code, same ESPN games, and LightGBM's preseason refit gives the same values on Linux
arm64.

- **Package**: `python -m scripts.daily_lambda <zip>` (about 52 MB zipped, 174 MB unzipped of the
  250 MB Lambda allows): fbb, the scripts the check runs, `data/history` and `data/model`, with
  numpy, scipy, LightGBM, joblib, httpx and pydantic for Linux arm64 at the versions in
  `requirements.txt`. numpy's and scipy's test suites are left out. LightGBM needs GCC's OpenMP
  library, which the Lambda runtime lacks, so the build copies the one scikit-learn's wheel bundles
  into `lib/libgomp.so.1`.
- **Cache**: fbb's cache and the inputs go to `/tmp`. The past seasons' game logs it reads (the
  absence table, last season's closing games; 23 MB, the files the PC fetched on 2026-11-01) are kept
  in `sims/cache/`. This season's logs are saved there after every run, so next season finds last
  season's.
- **Timing**: about 40 s on 2026-11-01 (week 1; prep about 25 s of it), at most 431 MB used. A full
  season's prep took 14 s on the PC. Only a new pool's first 64 leagues are waited for; they get what's
  left of the function's 15 minutes minus 90 s for the report. The rest of a batch, about 45 minutes of
  work on 9 of the project's 10 slots, runs after the function has finished.
- **Retries**: if Lambda is busy (the project runs at most 10 functions at once, and this one holds
  one of them) the calls back off and retry. If a run fails, Lambda runs it once more a minute or two
  later; leagues already done are skipped. If the schedule can't start the function, Scheduler
  retries for up to an hour.

Since 2026-11-01 the PC no longer needs AWS rights for this. The `run-daily-sims` policy that let
`courtside-publisher` upload inputs, list results and invoke `courtside-sims` was deleted, so a leaked
key in 1b can again only replace `live_<season>.json.gz`.

**After a release.** Both functions run the code from the package they were deployed with, so every release has
to redeploy them. `.github/workflows/update-sims.yml` does that when a release's tag is pushed, by running
`server/scripts/deploy_lambdas.py`:
1. `courtside-sims` first (older sims code can't always read the inputs a newer `courtside-daily-prep` writes:
   7.2.2's can't read 7.4's), then two leagues on it.
2. `courtside-daily-prep`, then its self-test (`{"action": "selftest"}`): it rebuilds this season's projections from
   ESPN and saves nothing.
3. A daily check with 64 more leagues (about 6 cents), which scores the whole pool on the new code.

If 1 or 2 fails, both functions get their old code back and the workflow fails, so GitHub emails whoever pushed the
tag. To run it by hand: "Run workflow" on `main` in the Actions tab, or `python -m scripts.deploy_lambdas --profile
courtside-sims-operator` from a checkout of `main` (that key can't fetch the functions' code yet: it needs
`lambda:GetFunction`). A run that is cancelled halfway doesn't undo anything; run it again.

The workflow holds no AWS key. GitHub vouches for the repository (OIDC), and AWS gives the job a pass for two hours
as the role `courtside-github-sims`. Only jobs on this repository's `v*` tags and its `main` branch can get one;
pull requests and forks can't. The role's ARN is the repository secret `AWS_SIMS_ROLE`, only to keep the project's
number out of the public logs. To cut it off, delete the role.

One thing stays manual: when a release changes what the sims play or how they're scored, set `ENGINE` in
`daily_sims.py` to its version. It's part of the pool's name, so the week's report doesn't mix two versions.

**What exists in AWS** (tagged `project=courtside`, `us-east-2`)

| Resource | Name |
|---|---|
| Lambda function | `courtside-sims` (Python 3.12, arm64, 3,008 MB, 15-minute timeout, async retries off) |
| IAM role | `courtside-sims-lambda`: Lambda may assume it for this function only; inline policy `sims-s3-and-logs` reads `sims/inputs/*`, writes `sims/results/*`, `sims/merged/*` and `sims/daily/*`, writes its own logs |
| CloudWatch log group | `/aws/lambda/courtside-sims` (14-day retention) |
| Lambda function | `courtside-daily-prep` (Python 3.12, arm64, 1,024 MB, 15-minute timeout, 1 async retry, handler `scripts.daily_lambda.handler`, env `SIMS_BUCKET`, `FBB_CACHE_DIR=/tmp/cache`) |
| IAM role | `courtside-daily-prep-lambda`: Lambda may assume it for this function only; inline policy `daily-prep-s3-sims-logs` writes `sims/inputs/inputs_*.json.gz`, reads and writes `sims/cache/*`, lists `sims/results/daily-*`, invokes `courtside-sims`, writes its own logs |
| CloudWatch log group | `/aws/lambda/courtside-daily-prep` (14-day retention) |
| EventBridge Scheduler | schedule group `courtside`, schedule `courtside-daily-sims`: `cron(30 7,18 * * ? *)` (7:30 AM and 6:30 PM) in America/New_York, input `{}`, 3 retries within an hour |
| IAM role | `courtside-daily-scheduler`: Scheduler may assume it for the `courtside` schedule group only; inline policy `invoke-daily-prep` invokes `courtside-daily-prep` and nothing else |
| IAM identity provider | `token.actions.githubusercontent.com` (audience `sts.amazonaws.com`): lets AWS check GitHub's word |
| IAM role | `courtside-github-sims`: GitHub jobs on this repository's `main` and `v*` tags may assume it, for up to 2 hours; inline policy `update-sims` reads and writes the two packages in `sims/code/`, lists `sims/inputs/`, and reads, updates and invokes the two functions |
| S3 objects | `sims/` in the bucket above: inputs, code, cache, results, merged, daily (about 230 MB on 2026-11-01). 127 MB of it is study run `r1` (`results/r1/` and `merged/r1.json.gz`), kept so the study can be re-scored without rerunning it. `code/` holds both packages (69 MB, plus 120 MB of old versions until the lifecycle rule drops them), `cache/` 23 MB plus this season's logs. A daily run adds about 35 KB per finished week: under 1 MB a day, about 60 MB a season |

**Cost.** Lambda bills $0.0000133334 per GB-second on arm64. A study league (both setting groups,
about 218 s at 3,008 MB) costs about $0.0085. Everything through 2026-10-31 took 212 invocations and
129,000 GB-seconds: $1.72 at list price. That covers the canary, the pilots, the 192-league study run
`r1`, its merge and the first daily run. Lambda's always-free allowance is 400,000 GB-seconds a month,
so the bill may show less, if this plan gets that allowance. The daily check runs one setting with no
playoff odds. At 32 leagues and 2,000 draws it cost 8 cents for the first two weeks of November, so
on 2026-11-14 it moved to the budget above: 2 runs a day of about 25,000 GB-seconds, $20 a month.
The first such run (6:30 PM that day, week 3) billed 25,244 GB-seconds in `courtside-sims` for 1,282
leagues. Later that night the user raised it to 37,500 a run, about $30 a month at list price. From
2026-11-15 to 2026-11-28 each run billed about 36,200 GB-seconds in `courtside-sims` (1.04 million in
14 days, $13.85 at list price; the free allowance covered the rest of the difference, so about $10
was billed). On 2026-11-28 the user doubled it to 75,000 a run: about 150,000 GB-seconds a day, $2.00
a day and $60 a month at list price. That is about 4.5 million GB-seconds a month, and the free
allowance covers 400,000 of them (it does apply on this plan: October's 129,000 GB-seconds cost
nothing), so the credits go down about $55 a month. On the free plan the project closes when they run
out, and at that pace the $188.86 left on 2026-11-28 would have lasted only to about 2027-03-10. So from
2027-02-01 the budget steps back to 37,500 a run (about $25 a month of credits), which leaves about $76 on
Feb 1 and about $30 on 2027-03-31. Check the balance against that pace now and then
(`aws freetier get-account-plan-state`, signed in as `courtside`); to move the date, change `STEP_DOWN` in
`daily_sims.py` and redeploy `courtside-daily-prep`. `GBS_PER_LEAGUE_WEEK` comes from two
2-league canaries on 2026-11-14 in
week 3, at 10,000 draws: 13.6 s billed cold and 12.4 s warm at 2.94 GB, so 6.7 and 6.1 GB-seconds a
league-week (the first estimate, 9.5, would have spent about $14 a month). It was 6.5 until 7.4. 7.3
was an estimate for 7.4's engine, and its first 64 leagues on AWS (2026-12-25, week 9) took 7.5, so it stays. If a run's REPORT lines in
`/aws/lambda/courtside-sims` add up to much more or less than `BUDGET_GBS`, change it and
redeploy `courtside-daily-prep`. To spend less,
lower `BUDGET_GBS`; to stop the growth, set it to 0 (each run then adds 32 leagues). `courtside-daily-prep` adds 40 s to a few minutes at 1 GB a morning plus
about 40 s an evening, about 2,000-6,000 GB-seconds a month (under $0.10). Scheduler's first 14 million invocations a month are
free. S3 storage and requests add about a cent.

To remove it all: delete the schedule `courtside-daily-sims` and the schedule group `courtside`
(`aws scheduler delete-schedule --name courtside-daily-sims --group-name courtside`, then
`aws scheduler delete-schedule-group --name courtside`), then the role `courtside-daily-scheduler`
(its inline policy `invoke-daily-prep` first). Then each function with its log group and role:
`aws lambda delete-function --function-name <function>`, `aws logs delete-log-group --log-group-name
/aws/lambda/<function>`, `aws iam delete-role-policy --role-name <role> --policy-name <policy>`,
`aws iam delete-role --role-name <role>`, for `courtside-daily-prep` (role
`courtside-daily-prep-lambda`, policy `daily-prep-s3-sims-logs`) and `courtside-sims` (role
`courtside-sims-lambda`, policy `sims-s3-and-logs`). Then
`aws s3 rm s3://courtside-<account-id>-us-east-2-an/sims/ --recursive`. Nothing else uses them. To
stop only the daily check, delete the schedule (or disable it with
`aws scheduler update-schedule ... --state DISABLED`). To drop only the study, remove
`sims/results/r1/` and `sims/merged/r1.json.gz`. The bucket is versioned and its
`expire-old-versions` rule always keeps a file's 3 newest old versions, so a delete only hides them:
delete those versions too (`aws s3api list-object-versions`, then `delete-object --version-id`) to
free the space.

## Hosted Courtside

The Render-hosted server can't reach stats.nba.com, so before 0.5.0 hosted Courtside had no xFP. It
now reads the CloudFront file like the desktop app does, with no AWS credential involved.
