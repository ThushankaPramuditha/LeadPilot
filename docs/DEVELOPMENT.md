# LeadPilot: development and operations

Setup, running the pipeline by hand, operations and the pilot run. For what the product
does, see the [README](../README.md); for the design, [ARCHITECTURE.md](../ARCHITECTURE.md)
and [DESIGN.md](../DESIGN.md).

## Layout

- `apps/api` — Python 3.12 / FastAPI backend, Celery workers, agents, provider adapters
- `apps/web` — Next.js (App Router) frontend

## Getting started

### Without Docker (local PostgreSQL)

```powershell
# once: create the dev and test databases (prompts for the postgres password)
psql -U postgres -c "CREATE ROLE leadpilot LOGIN PASSWORD 'leadpilot';"
psql -U postgres -c "CREATE DATABASE leadpilot OWNER leadpilot;"
psql -U postgres -c "CREATE DATABASE leadpilot_test OWNER leadpilot;"

copy .env.example .env          # fill in values; never commit .env
cd apps/api
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"
.venv/Scripts/alembic upgrade head
.venv/Scripts/uvicorn app.main:app --reload
.venv/Scripts/pytest            # integration tests use TEST_DATABASE_URL; skipped if unreachable
```

### Sign-in (Auth.js)

Users sign in to the web app with Google or email + password; there is no self sign-up.
The Next.js server keeps the session and calls the API through `/api/backend/*`, adding a
2-minute RS256 token (`sub` = user id) that the API verifies with `AUTH_PUBLIC_KEY_PATH`.

```powershell
cd apps/api
.venv/Scripts/python scripts/dev_setup.py                     # key pair + Dev Company admin
.venv/Scripts/python scripts/users.py set-password admin@dev.leadpilot.local
.venv/Scripts/python scripts/users.py add you@company.com --client "Dev Company"
copy ..\web\.env.example ..\web\.env.local                    # then fill in (see comments)
cd ../web; npm install; npm run dev                           # http://localhost:3000/login
```

`INTERNAL_API_KEY` must match in `.env` and `apps/web/.env.local`. For Google, create an
OAuth client (web application) with redirect URI
`http://localhost:3000/api/auth/callback/google` and set `AUTH_GOOGLE_ID` / `AUTH_GOOGLE_SECRET`.

### Lead sourcing and validation (Apollo + MillionVerifier)

Each client connects Apollo and MillionVerifier keys on the onboarding page and sets
"New leads per day" (0 = off). Celery Beat runs `run_sourcing` daily and
`validate_new_leads` every 10 minutes. Without Redis/Celery, run the steps by hand:

```powershell
cd apps/api
.venv/Scripts/python scripts/pipeline.py connect-dev-keys --client "Dev Company"  # DEV_*_API_KEY from .env
.venv/Scripts/python scripts/pipeline.py source --client "Dev Company" --limit 5   # spends ~5 Apollo credits
.venv/Scripts/python scripts/pipeline.py validate --client "Dev Company"           # CSV uploads, deferred leads
.venv/Scripts/python scripts/pipeline.py research --client "Dev Company" --limit 3 # briefs for qualified leads
.venv/Scripts/python scripts/pipeline.py write --client "Dev Company" --limit 3    # messages + QA
.venv/Scripts/python scripts/pipeline.py push --client "Dev Company"               # to HeyReach/Instantly, if connected
.venv/Scripts/python scripts/pipeline.py export --client "Dev Company" --channel email --out approved.csv
# any step for one lead: research|write|push --client "Dev Company" --lead <lead id>
```

Apollo search is free; enrichment (email, LinkedIn URL) costs about one credit per new
person, so people already stored are skipped first. Emails Apollo marks verified skip
the paid MillionVerifier check (`TRUST_SOURCE_VERIFIED_EMAILS`).

Qualified leads are then researched (OpenAI web search on the company and the person,
then a structured brief, about $0.20 per lead in the first live run). Company notes are cached per
domain for 7 days and shared by all clients. The brief appears on the lead's page.

Messages are then written for the lead's channels (LinkedIn and/or email, §10.1
variables) and checked: code checks first (lengths, placeholders, names, banned
phrases), then an LLM review. A failed check gets one rewrite. Copilot leads, and any
lead whose messages fail QA twice, wait on the Review page; autopilot leads that pass
are approved automatically. QA issues are blockers (must be fixed) or suggestions
(shown to the reviewer, never fail QA). Writing and QA cost about $0.05 per lead per
round. No HeyReach or Instantly connection is needed until sending.

Approved leads are sent from the Sending page. Once HeyReach and/or Instantly are
connected (onboarding: API key + campaign mapping; LinkedIn also needs a sender
account), `push_due_leads` pushes them every 5 minutes: LinkedIn on day 0, email
`EMAIL_STAGGER_DAYS` later, with retries and backoff. Until then, download each
channel's CSV and import it into the tool by hand; "Download & mark as sent" records
the hand-off so those leads are never pushed later.

Replies, bounces and unsubscribes arrive by webhook. Connecting HeyReach or Instantly
shows a webhook URL and a secret once:

- **HeyReach** cannot send custom headers: use the full URL including `?token=<secret>`,
  with `MESSAGE_REPLY_RECEIVED` (or `EVERY_MESSAGE_REPLY_RECEIVED`) and
  `CONNECTION_REQUEST_ACCEPTED`.
- **Instantly**: add a custom header `X-Webhook-Secret: <secret>`, with `reply_received`,
  `email_bounced` and `lead_unsubscribed` (or `all_events`).

A reply moves the lead to `replied` and stops the other channel (HeyReach
`StopLeadInCampaign`; Instantly: the lead is removed from the campaign). A hard bounce
marks the email invalid; an unsubscribe adds a suppression and closes the lead. Leads
sent by CSV cannot be stopped automatically: the audit log records `lead.stop_by_hand`.
`PUBLIC_API_URL` must be the API's public address for the webhook URL to be right.

Each reply is then classified (`MODEL_CLASSIFIER`): `interested` → the lead becomes
interested and the client's admins are alerted; `not_now` → not now (with a follow-up
date); `not_interested` → closed; `unsubscribe` → suppressed on both channels and
closed; out-of-office and referral replies stay `replied` and wait on the Replies
page. Below `CLASSIFIER_REVIEW_THRESHOLD` the label is only a suggestion and the reply
waits for a person (an unsubscribe is applied anyway). `classify_pending_replies`
retries failed classifications and alerts every 10 minutes.

Alerts go by email to every `client_admin` (set `SMTP_HOST`, `SMTP_PORT`,
`SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`; with no `SMTP_HOST` email is skipped)
and, if the client connected one, to Slack: create an incoming webhook in Slack
(<https://api.slack.com/messaging/webhooks>) and paste its `https://hooks.slack.com/...`
URL under Slack in Onboarding. Alerts carry the lead's name, a one-line summary and a
link built from `WEB_APP_URL`, never the reply text. The dashboard shows this month's
numbers, spend against the budget and what is waiting; the Replies page has the
interested report and its CSV.

### Running it (budgets, closing, monitoring)

- **Budgets**: every paid step checks the client's monthly budget first and stops at
  the cap. `check_budgets` (hourly) alerts the client's admins, by the same email and
  Slack channels, once at `BUDGET_WARNING_SHARE` (80%) and once when the budget is
  reached, per calendar month (UTC).
- **Finished sequences**: `close_finished_sequences` (hourly) closes `in_sequence`
  leads with no reply once every channel they were sent on has finished: a matching
  `campaign_completed` webhook, or `LINKEDIN_SEQUENCE_DAYS` / `EMAIL_SEQUENCE_DAYS`
  after the push. Set these to your sequences' length plus a few days. A lead with a
  channel still waiting to be sent stays open.
- **Health**: `GET /health` (the process answers) and `GET /health/ready` (database and
  Redis; 503 otherwise) for the load balancer or uptime checks.
- **Errors**: set `SENTRY_DSN` to send errors from the API and the worker to Sentry. No
  request bodies, headers, query strings, prompts, SQL values or local variables are
  sent. `ALERT ...` log lines (a push or webhook gave up) arrive as Sentry events.
- **Platform admin**: `GET /api/v1/admin/clients` lists every client with its problems
  (rejected keys, pushes or webhook events that gave up, budget reached) and what is
  waiting; `GET /api/v1/admin/costs?month=YYYY-MM` gives spend per client and kind.
  Only `platform_admin` users can call them (`scripts/users.py` sets roles).

### Pilot run (sandbox campaigns)

`tests/integration/test_end_to_end.py` runs one lead through every step with fake
providers. Before a pilot client goes live, repeat it for real against **test
campaigns** (not their live ones), with 2–3 leads whose addresses you control:

1. Create a sandbox client, set its profile, a low `monthly_budget_usd` (e.g. 10) and
   copilot mode. Connect Apollo, MillionVerifier, HeyReach, Instantly and Slack.
2. Map a HeyReach and an Instantly **test** campaign that use the `li_*` / `email_*`
   variables (§10.1 of [ARCHITECTURE.md](../ARCHITECTURE.md)), and set both tools' webhooks as shown in
   Onboarding. `PUBLIC_API_URL` must be reachable from the internet (e.g. a tunnel).
3. Import the test leads by CSV (`/leads` → Upload), then run each step and check it:
   `pipeline.py validate --client "<name>"`, then
   `pipeline.py research|write --client "<name>" --lead <id>`; approve in Review;
   `pipeline.py push --client "<name>"`; confirm the leads appear in both campaigns.
4. Reply from a test inbox: the reply should appear under Replies, the LinkedIn step
   should stop in HeyReach within 5 minutes, and an interested reply should alert.
5. Save the real webhook payloads (reply, bounce, unsubscribe, connection accepted,
   campaign completed) into `apps/api/tests/fixtures/` in place of the documented
   samples, and confirm the open points in ARCHITECTURE.md §9 (HeyReach payloads and
   DRAFT campaigns, Instantly lead removal keeps the thread).

### With Docker

```bash
make dev                # postgres (host port 5433), redis, api, worker, beat, web
make migrate
make check              # lint + typecheck + tests
```

## Multi-tenancy

Every request resolves a `TenantContext` from its JWT (`app/core/tenancy.py`). Routes use
`Tenant` / `TenantDB` dependencies; services filter by `client_id`; PostgreSQL row-level
security (`app/core/rls.py`) is the second layer. New tenant tables must enable RLS in their
migration and get cases in `tests/integration/test_tenant_isolation.py`.
