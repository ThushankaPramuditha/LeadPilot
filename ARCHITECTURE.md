# ARCHITECTURE.md

AI lead generation platform — architecture for the MVP.

This file is the technical source of truth for building the platform. It is written for human developers **and** AI coding agents. Requirement IDs (for example `RES-04`) refer to the Software Requirements Specification (SRS).

> **Scope:** MVP only — the "M" (must have) requirements in the SRS. Do not build "S" or "C" requirements unless a task explicitly asks for them.

---

## 1. How to use this file (for AI coding agents)

1. Read this whole file before starting any task.
2. Find the module your task belongs to in [§5 Repository layout](#5-repository-layout) and stay inside it.
3. Follow the contracts in §7–§10 exactly (schemas, interfaces, status transitions, variable names). If a task seems to need a contract change, stop and ask; do not change it silently.
4. Follow [§16 Rules for AI coding agents](#16-rules-for-ai-coding-agents).
5. Every change ships with tests (§14) and keeps `make check` green.

---

## 2. System overview

The platform decides **who** to contact and **what** to say. Sending is delegated:

- **LinkedIn** → HeyReach campaigns
- **Email** → Instantly campaigns

HeyReach and Instantly campaigns contain only structure (steps, delays). Every message step is a variable (for example `{{email_1_body}}`) that the platform fills per lead.

```mermaid
flowchart TD
    SRC[Lead data sources<br/>Apollo API, CSV upload] --> SA[Sourcing agents]
    SA --> VAL[Validation and scoring]
    VAL --> DB[(PostgreSQL<br/>lead database)]
    DB --> RES[Research agent<br/>OpenAI + web search]
    RES --> WRT[Writing agent<br/>OpenAI]
    WRT --> QA[QA agent<br/>OpenAI]
    QA -->|copilot mode| REV[Client approval queue]
    QA -->|autopilot mode| ORC
    REV --> ORC[Orchestrator<br/>deterministic code]
    ORC --> HR[HeyReach<br/>LinkedIn campaigns]
    ORC --> IN[Instantly<br/>email campaigns]
    HR -->|webhooks| WH[Webhook handler]
    IN -->|webhooks| WH
    WH -->|stop other channel| HR
    WH -->|stop other channel| IN
    WH --> CLS[Reply classifier<br/>OpenAI]
    CLS --> OUT[Interested-lead report,<br/>alerts, dashboard]
```

Key principles:

- **One lead database, one status per lead.** Agents never pass files to each other; they read and write lead records and status.
- **AI only where judgment is needed.** Research, writing, QA, reply classification and onboarding drafts use OpenAI. The orchestrator and webhook handler are plain, deterministic code.
- **Every external service sits behind an interface** (§9) so it can be replaced or mocked.
- **Every record belongs to one client** (`client_id`). No query runs without it.

---

## 3. Tech stack

| Layer | Technology |
| --- | --- |
| Frontend | Next.js (TypeScript, App Router) |
| Backend API | Python 3.12 + FastAPI |
| Data models | Pydantic v2 (API schemas and OpenAI structured outputs) |
| Database | PostgreSQL 16 |
| ORM and migrations | SQLAlchemy 2 (async) + Alembic |
| Job queue / workers | Celery + Redis |
| Scheduled jobs | Celery Beat |
| Cache / rate limits | Redis |
| AI | OpenAI API — Responses API, `web_search` tool, strict `json_schema` outputs |
| File storage | S3-compatible storage |
| Auth | Auth.js (Google + email/password) in Next.js; short-lived RS256 JWT verified by FastAPI (§11.1) |
| Secrets | Cloud KMS / secret manager (envelope encryption of client API keys) |
| Monitoring | Sentry; Langfuse (or similar) for LLM tracing and cost |
| Local dev | Docker Compose (Postgres, Redis, API, worker, beat, web) |

---

## 4. Runtime components

| Process | Command (example) | Responsibility |
| --- | --- | --- |
| `web` | `next start` | User interface |
| `api` | `uvicorn app.main:app` | REST API for the frontend, webhook endpoints |
| `worker` | `celery -A app.worker worker` | Runs all agent and orchestrator tasks |
| `beat` | `celery -A app.worker beat` | Triggers scheduled jobs (§10.4) |
| `postgres` | managed | System of record |
| `redis` | managed | Celery broker, cache, rate-limit counters |

Webhook endpoints **only validate, store and enqueue**. All processing happens in `worker`.

---

## 5. Repository layout

Monorepo:

```
/
├── ARCHITECTURE.md
├── docker-compose.yml
├── Makefile                      # make dev | test | lint | check | migrate
├── apps/
│   ├── web/                      # Next.js frontend
│   │   ├── app/                  # routes: login, onboarding, leads, review, replies, dashboard, settings
│   │   │   └── api/              # auth/[...nextauth] (Auth.js), backend/[...path] (API proxy)
│   │   ├── components/
│   │   └── lib/api/              # typed client generated from the FastAPI OpenAPI schema
│   └── api/                      # Python backend
│       ├── pyproject.toml
│       ├── alembic/
│       ├── app/
│       │   ├── main.py           # FastAPI app factory
│       │   ├── worker.py         # Celery app + beat schedule
│       │   ├── config.py         # settings from environment (pydantic-settings)
│       │   ├── core/             # db session, tenancy, auth, logging, errors, crypto
│       │   ├── models/           # SQLAlchemy models (one file per entity)
│       │   ├── schemas/          # Pydantic API schemas
│       │   ├── api/              # FastAPI routers (thin: validate → call service)
│       │   │   └── webhooks/     # heyreach.py, instantly.py
│       │   ├── services/         # business logic, no HTTP, no LLM prompts
│       │   ├── agents/           # one package per agent (§8)
│       │   │   ├── llm/          # shared OpenAI client, retries, cost tracking
│       │   │   ├── onboarding/
│       │   │   ├── research/
│       │   │   ├── writing/
│       │   │   ├── qa/
│       │   │   └── classifier/
│       │   ├── providers/        # external service adapters (§9)
│       │   │   ├── sources/      # apollo.py, csv_upload.py
│       │   │   ├── linkedin/     # heyreach.py
│       │   │   ├── email/        # instantly.py
│       │   │   ├── enrichment/   # linkedin_rapidapi.py (LinkedIn profile/company data)
│       │   │   └── verification/ # verifier.py (MillionVerifier)
│       │   ├── orchestrator/     # push, stagger, stop, close logic
│       │   └── tasks/            # Celery task entry points (thin wrappers)
│       ├── scripts/              # dev_setup.py, users.py, pipeline.py, export_openapi.py
│       └── tests/
│           ├── unit/
│           ├── integration/      # real Postgres + Redis, mocked providers
│           └── fixtures/         # recorded provider payloads, sample leads
```

### Dependency rules

```
api  →  services  →  models
tasks → services / agents / orchestrator
agents → agents/llm, schemas   (never import api/, never touch HTTP)
orchestrator → providers (via interfaces), services
providers → external HTTP only (no DB access)
```

- Routers and Celery tasks are thin. Logic lives in `services/`, `agents/` or `orchestrator/`.
- Only `providers/` calls external services (except OpenAI, which goes through `agents/llm/`).
- Prompts live next to their agent in `prompts.py`, never inline in services.

---

## 6. Data model

All tables have `id` (UUID), `client_id` (except `clients` and global suppression rows), `created_at`, `updated_at`.

| Table | Key columns | Notes |
| --- | --- | --- |
| `clients` | name, plan, mode (`copilot`/`autopilot`), offer, icp (JSONB), brand_voice, banned_phrases (JSONB), score_threshold, monthly_budget_usd, daily_lead_quota | One per subscribing business. `daily_lead_quota` = new leads sourced per day; 0 (default) = sourcing off |
| `users` | client_id, email, role (`platform_admin`/`client_admin`/`client_user`), auth_provider_id, password_hash, failed_logins, locked_until | No self sign-up. `auth_provider_id` = `google\|<sub>` once linked; `password_hash` is Argon2id (§11.1) |
| `integrations` | client_id, provider (`heyreach`/`instantly`/`apollo`/`verifier`), api_key_encrypted, webhook_secret_hash, status (`pending`/`active`/`invalid`) | Keys never returned by the API. Set to `invalid` when the provider later rejects the saved key |
| `campaign_mappings` | client_id, channel (`linkedin`/`email`), external_campaign_id, external_campaign_name, linkedin_account_id (nullable) | MVP: one cold campaign per channel per client. Name stored at mapping time so pages need no provider call |
| `leads` | client_id, first_name, last_name, title, company_name, company_domain, email, email_status, linkedin_url, seniority, industry, company_size, location, source, source_ref, icp_score, status, status_reason, rejected_reason, last_contacted_at | Unique `(client_id, email)` and `(client_id, linkedin_url)` where not null. seniority/industry/company_size/location are scoring inputs (§8.6). Index `(client_id, source_ref)` |
| `lead_status_history` | lead_id, from_status, to_status, reason, actor | Written on every transition |
| `company_research_cache` | company_domain, notes, sources (JSONB), expires_at | Global, 7-day TTL (`RES-03`) |
| `research_briefs` | lead_id, brief (JSONB), sources (JSONB), models (JSONB) | |
| `message_sets` | lead_id, version, variables (JSONB), qa_result (JSONB), qa_passed, approved_by, approved_at, pushed_linkedin_at, pushed_email_at | Never updated in place after approval; new version instead |
| `webhook_events` | client_id, provider, event_type, dedupe_key (unique), payload (JSONB), processed_at, error | Raw events |
| `replies` | lead_id, channel, text, classification, follow_up_date, referral (JSONB) | |
| `suppressions` | client_id (nullable = global), email, domain, linkedin_url, reason | Checked before every push |
| `cost_records` | client_id, lead_id, kind (`llm_tokens`/`web_search`/`data_credit`/`verification`), quantity, cost_usd, model | Never updated. Provider prices from config (§15) |
| `source_cursors` | client_id, source, query_hash, next_page, total_available, last_run_at, last_error | Where each client's search at a lead source resumes (§10.2.1). Unique `(client_id, source)` |
| `audit_log` | client_id, user_id (nullable), actor, action, target_type, target_id, details (JSONB) | Append-only (a trigger blocks updates). `details` never holds secrets or message text (§11) |
| `jobs_audit` | client_id, kind, ref_id, status, error | Optional operational log |

### 6.1 Lead status lifecycle

Statuses (enum `LeadStatus`):

`new → verified → qualified → researched → approved → in_sequence → replied → interested | not_now | closed`, plus `rejected`.

| From | To | Trigger |
| --- | --- | --- |
| `new` | `verified` | Dedupe, email verification and suppression checks pass |
| `new` | `rejected` | Duplicate, suppressed, existing customer, competitor, or contacted in last 90 days |
| `verified` | `qualified` | `icp_score >= client.score_threshold` |
| `verified` | `rejected` | Score below threshold |
| `qualified` | `researched` | Research brief and message set created |
| `qualified` | `rejected` | Research flags do-not-contact |
| `researched` | `approved` | QA passed (autopilot) or QA passed + client approved (copilot) |
| `researched` | `rejected` | QA failed twice and reviewer rejected |
| `approved` | `in_sequence` | Pushed to at least one channel |
| `in_sequence` | `replied` | Reply webhook on any channel |
| `in_sequence` | `closed` | Sequences finished with no reply, bounce on only channel, or unsubscribe |
| `replied` | `interested` / `not_now` / `closed` | Reply classification |

Rules:

- **All transitions go through `services/lead_status.py::transition(lead, to, reason, actor)`.** It validates against the table above, writes `lead_status_history`, and raises `InvalidTransition` otherwise. Never assign `lead.status` directly.
- `rejected` and `closed` are terminal in the MVP.

---

## 7. OpenAI usage (shared)

All OpenAI calls go through `agents/llm/client.py`:

- `get_client()` — one lazily created `AsyncOpenAI` client.
- `call_structured(model, prompt, schema, name)` — Responses API with `text.format = {type: "json_schema", strict: true}`; returns a validated Pydantic object.
- `call_web_research(model, prompt)` — Responses API with `tools=[{"type": "web_search"}]`; returns text + `url_citation` sources.
- Retries with exponential backoff on rate-limit and server errors.
- Records tokens and web searches to `cost_records` for every call (`ADM-02`).
- Model names come from config (`MODEL_RESEARCH`, `MODEL_WRITING`, `MODEL_QA`, `MODEL_CLASSIFIER`, `MODEL_ONBOARDING`). Never hard-code a model name.

Do **not** combine `web_search` and strict JSON output in one call; research first, then structure in a second call.

---

## 8. Agents

Each agent package contains `agent.py` (entry function), `prompts.py`, `schemas.py` (Pydantic output) and tests. Each agent is a pure async function of its inputs plus the LLM client; persistence happens in the calling task.

### 8.1 Onboarding drafter (`ONB-02`)

- **Input:** client website URL.
- **Output (`OnboardingDraft`):** offer, ideal_customer, pain_points[], brand_voice, suggested_titles[], suggested_industries[].
- **Calls:** `call_web_research` on the website → `call_structured`.
- Result is shown to the client admin for editing; never saved without confirmation.

### 8.2 Research agent (`RES-01`–`RES-05`)

- **Input:** `Lead`, `ClientProfile`.
- **Output (`ResearchBrief`):** company_summary, what_they_sell, recent_events[{fact, date, source_url}], hiring_signals[], tech_signals[], person_context{role_focus, public_activity[]}, likely_pain_points[], personalization_hooks[{hook, source_url, confidence}], icp_fit_score, icp_fit_reason, do_not_contact_flags[].
- **Calls:** company research (cached per domain, 7 days) and person research in parallel → structuring call.
- **Rules:** professional information only (`CMP-02`); drop any hook whose `source_url` was not returned by the search (`RES-05`).
- Reference implementation: `research_agent.py` (port into `agents/research/`).

### 8.3 Writing agent (`WRT-01`–`WRT-05`)

- **Input:** `ResearchBrief`, `ClientProfile`, available channels for the lead.
- **Output (`MessageVariables`):** exactly the variables in §10.1, for the channels the lead has.
- **Rules:** use only facts in the brief; follow brand voice and banned phrases; LinkedIn and email openers must differ; `li_invite` within LinkedIn's connection-note limit (configurable, default 280 characters to leave margin).

### 8.4 QA agent (`QA-01`–`QA-04`)

- **Input:** `MessageVariables`, `ResearchBrief`, `ClientProfile`.
- **Output (`QAResult`):** passed (bool), issues[{variable, type, detail}], where type ∈ `unsupported_fact`, `wrong_name`, `placeholder`, `too_long`, `banned_claim`, `off_brand`, `other`.
- **Rules:** separate call and prompt from the writing agent. Deterministic checks run first in code (length limits, `{{` leftovers, lead name and company present where expected, banned phrases); the LLM check runs only if those pass.
- **Flow:** fail → writing agent rewrites once with the issues → QA again → second fail goes to the human review queue.

### 8.5 Reply classifier (`CLS-01`–`CLS-03`)

- **Input:** reply text, channel, the message that was replied to, lead context.
- **Output (`ReplyClassification`):** label ∈ `interested`, `not_now`, `out_of_office`, `referral`, `not_interested`, `unsubscribe`; confidence; follow_up_date (nullable); referral{name, email, title} (nullable); summary.
- Low confidence (< 0.6, configurable) → mark for human review; do not auto-close.

### 8.6 Lead scoring (`VAL-04`)

Scoring in the MVP is rule-based code in `services/scoring.py` (title, seniority, industry, company size, location vs ICP). The research agent's `icp_fit_score` is stored separately and shown to users; it does not change the gate unless a task says so.

---

## 9. Provider interfaces

Defined in `providers/base.py` as `typing.Protocol` classes. Business code depends only on these.

```python
class LeadSource(Protocol):
    name: str
    async def search(self, client: ClientProfile, limit: int, *,
                     start_page: int = 1,
                     exclude_refs: Collection[str] = ()) -> SourcingResult: ...
    # SourcingResult: leads: list[RawLead], credits_used, next_page (None = exhausted),
    # total_available, error, out_of_credits

class EmailVerifier(Protocol):
    async def verify(self, emails: list[str]) -> dict[str, EmailStatus]: ...  # valid | invalid | risky | unknown

class LinkedInSender(Protocol):   # HeyReach
    async def add_leads(self, campaign_id: str, account_id: str | None,
                        leads: list[OutboundLead]) -> PushResult: ...       # max 100 per call
    async def stop_lead(self, campaign_id: str, linkedin_url: str) -> None: ...
    async def list_campaigns(self) -> list[ExternalCampaign]: ...
    async def check_credentials(self) -> bool: ...

class EmailSender(Protocol):       # Instantly
    async def add_leads(self, campaign_id: str, leads: list[OutboundLead]) -> PushResult: ...  # batched
    async def stop_lead(self, campaign_id: str, email: str) -> None: ...
    async def list_campaigns(self) -> list[ExternalCampaign]: ...
    async def check_credentials(self) -> bool: ...
```

- `OutboundLead` carries identity fields plus `variables: dict[str, str]` (§10.1).
- `LeadSource.search` skips people in `exclude_refs` (stable source ids, e.g. `apollo:<id>`) **before** any paid call, and resumes at `start_page`. If a paid call fails part-way it returns what was already paid for, with `error` set, rather than raising.
- Adapters raise `ProviderAuthError` (key rejected), `ProviderUnavailable` (unreachable after retries), `ProviderOutOfCredits` (account empty) or `ProviderError` (other refusals), all from `providers/http.py`.
- Adapters are created per client from `integrations` by `providers/factory.py`.
- Each adapter has a fake implementation in `tests/fakes/` used by all non-provider tests.
- **Before implementing an adapter, check the provider's current API docs** for endpoint paths, payload shapes, limits and webhook payloads, and save sample payloads in `tests/fixtures/`. Known constraints to verify:
  - HeyReach: custom field names must exactly match sequence variables; confirm accepted characters and length for long message text.
  - Instantly: API v2 with Bearer key; `custom_variables` on leads; webhooks require a qualifying plan; payloads have no event ID.
  - Apollo: people search (`/mixed_people/api_search`) is free but returns no emails; enrichment (`/people/bulk_match`, max 10 per call) costs about one credit per person.
  - MillionVerifier: single-check API takes the key in the query string (keep `httpx`/`httpcore` logging at WARNING); always HTTP 200, errors are in the `result`/`error` fields.

---

## 10. Core flows

### 10.1 Campaign variable contract

| Channel | Step | Variable |
| --- | --- | --- |
| LinkedIn | Connection request note | `li_invite` |
| LinkedIn | Message after acceptance | `li_msg_1` |
| LinkedIn | Follow-up 1 | `li_followup_1` |
| LinkedIn | Follow-up 2 | `li_followup_2` |
| Email | First email subject | `email_1_subject` |
| Email | First email body | `email_1_body` |
| Email | Follow-up 1 (same thread) | `email_2_body` |
| Email | Follow-up 2, close-out | `email_3_body` |

Defined once in `agents/writing/schemas.py` and imported everywhere else. Client campaigns in HeyReach and Instantly must use these exact names (shown in onboarding instructions).

### 10.2 Lead pipeline

```
sourcing task (per source, per client, parallel)
  → validation task: dedupe → suppression → verify email → score   [new → verified → qualified | rejected]
  → research task                                                   [qualified → researched | rejected]
  → writing task → qa task (→ rewrite once → qa)                     [message_set created]
  → copilot: wait for approval | autopilot: approve                 [researched → approved]
  → push task                                                       [approved → in_sequence]
```

Each arrow is a Celery task that loads the lead by id, checks its current status, does one step and transitions it. Tasks are safe to retry (§12).

#### 10.2.1 Sourcing and validation details

- **Sourcing** (`services/sourcing.py`) runs per client: only with a complete profile, an `active` Apollo integration, budget left and `daily_lead_quota` not used up today (an explicit limit, e.g. from `scripts/pipeline.py`, replaces the quota). It reads the client's `source_cursors` row (reset when the ICP-derived search changes) and the source refs already stored, calls the source outside any DB transaction, then inserts `new` leads, a `data_credit` cost record, the new cursor and an audit row.
- **Dedupe** happens when leads are created (`services/lead_intake.py`, shared by CSV upload and sourcing): a lead whose normalised email or LinkedIn URL already exists for the client is never stored.
- **Validation** (`services/validation.py`) per batch of `new` leads: suppression → recontact cooldown → role mailbox check (`info@`, `sales@` … count as undeliverable) → paid email check only where needed (emails the source marked verified are trusted when `TRUST_SOURCE_VERIFIED_EMAILS`) → `verified` → score → `qualified` | `rejected`. Each lead is finished in its own transaction.
- A lead whose email cannot be checked yet (no verifier, verifier down, out of credits, budget reached) **stays `new`** and is retried by `validate_new_leads`.
- An undeliverable email with a LinkedIn URL continues as LinkedIn-only (`email_status = invalid`); with no usable channel the lead is rejected.

### 10.3 Push and stagger (orchestrator, `ORC-02`–`ORC-05`)

- Re-check suppression immediately before every push (`CMP-04`).
- Lead with a LinkedIn URL → push to HeyReach on day 0.
- Lead with a valid email → push to Instantly after `EMAIL_STAGGER_DAYS` (default 2) via a scheduled task.
- Lead with only one channel → that channel only, no delay.
- Batch up to 100 leads per provider call; respect per-client rate limits in Redis.
- Record `pushed_linkedin_at` / `pushed_email_at`. Never push the same message set to the same channel twice.

### 10.4 Scheduled jobs (Celery Beat)

| Job | Frequency | Purpose |
| --- | --- | --- |
| `run_sourcing` | daily per client | Pull new leads within quota (`SRC-05`), then validate them |
| `validate_new_leads` | every 10 min | Validate `new` leads: CSV uploads and leads waiting for an email check |
| `push_due_email_leads` | every 15 min | Push leads whose email stagger has elapsed |
| `close_finished_sequences` | hourly | Close `in_sequence` leads whose sequences have ended with no reply (`ORC-05`) |
| `retry_failed_pushes` | every 15 min | Retry with backoff; alert after repeated failures (`ORC-06`) |
| `process_stale_webhook_events` | every 5 min | Safety net for events not yet processed |

For `close_finished_sequences`: use the provider's completion signal where one exists (Instantly `campaign_completed` / lead status). If HeyReach exposes no per-lead completion event, close after the campaign's configured total duration plus a buffer. Verify this against the HeyReach API before implementing.

### 10.5 Webhook flow (`WHK-01`–`WHK-06`)

```
POST /webhooks/{provider}/{client_id}
  1. Verify secret header against integrations.webhook_secret_hash → 401 if wrong
  2. Build dedupe_key = sha256(provider | event_type | lead identifier | timestamp | campaign_id)
  3. INSERT webhook_events ... ON CONFLICT (dedupe_key) DO NOTHING
  4. Enqueue process_webhook_event(event_id); return 200 immediately
```

`process_webhook_event`:

| Event | Action |
| --- | --- |
| Reply (either channel) | `stop_lead` on the other channel → transition to `replied` → enqueue classifier. Target: other channel stopped within 5 minutes (`WHK-05`) |
| Auto-reply / out of office | Store; do not stop sequences; no status change in MVP |
| Email bounced | `email_status = invalid`; if LinkedIn not active, close lead (`WHK-06`) |
| Unsubscribed | Add to client suppression; stop all channels; close lead (`WHK-06`, `CMP-03`) |
| Connection accepted | Store event only |

Lead matching: Instantly by `lead_email`, HeyReach by LinkedIn profile URL (normalised: lowercase, no trailing slash, no query string).

### 10.6 Reply routing

| Classification | Result |
| --- | --- |
| `interested` | `interested`; add to report; alert client admins by email and Slack (`CLS-03`) |
| `not_now` | `not_now`; store `follow_up_date` |
| `out_of_office` | Keep `replied`; store for review |
| `referral` | Keep `replied`; store referral details for review |
| `not_interested` | `closed` |
| `unsubscribe` | Suppress; `closed` |

---

## 11. Multi-tenancy and security

- **Every request resolves a `TenantContext(client_id, user_id, role)`** from the JWT in `core/tenancy.py`. Services require it as an argument.
- Background work for one client (sourcing, validation) uses `TenantContext.system(client_id)` (`user_id = None`, actor `system`) with `client_session(client_id)`, so RLS still applies. Only cross-tenant beat jobs and admin use `system_session()`.
- **Every repository query filters by `client_id`.** PostgreSQL row-level security is enabled as a second layer, using `SET app.client_id` per session.
- A test suite (`tests/integration/test_tenant_isolation.py`) creates two clients and asserts no cross-access for every router (`SEC-01`).
- Client API keys: encrypted with envelope encryption (`core/crypto.py`); decrypted only inside `providers/factory.py`; never logged or returned (`SEC-02`).
- Webhook secrets: stored as hashes; compared in constant time.
- Audit log rows (`audit_log`, written by `core/audit.record()` in the same transaction as the change) for logins, settings changes, imports, sourcing runs, approvals, exports and deletions (`SEC-05`). Action names in use are listed in `core/audit.py`.
- Logs never contain API keys, full message bodies or reply text at `INFO` level.

### 11.1 Sign-in (Auth.js)

- Users sign in to the web app with Google or email + password. There is no self sign-up: accounts are created by an admin (`scripts/users.py` until invitations exist).
- Auth.js runs in the Next.js server with a JWT session cookie (8 h). Sign-in decisions are made by the API through `POST /internal/auth/password` and `POST /internal/auth/google`, protected by the shared `INTERNAL_API_KEY` header and hidden from the OpenAPI schema.
- Passwords: Argon2id, minimum 10 characters; 5 failed attempts lock the account for 15 minutes; unknown email, wrong password and locked account give the same answer. Google links on first sign-in to the user with the same verified email (`auth_provider_id = google|<sub>`).
- The browser never holds an API token. It calls `/api/backend/*` on the Next.js server, which checks the session, refuses cross-site writes, and forwards to `/api/v1/*` with a 2-minute RS256 JWT (`sub` = user id, `aud` = `AUTH_AUDIENCE`). The API verifies it with `AUTH_PUBLIC_KEY_PATH` (or `AUTH_JWKS_URL` for an external identity provider).

---

## 12. Reliability and idempotency

- All external calls: timeout, retry with exponential backoff + jitter, max attempts from config (`NFR-04`).
- Celery tasks: `acks_late=True`, idempotent by design — check current status before acting; use DB unique constraints (`webhook_events.dedupe_key`, `message_sets` push timestamps) as the final guard (`NFR-05`).
- One failed lead never fails a batch: catch per lead, record the error, continue.
- Per-client concurrency limits and budgets checked before OpenAI or data-credit spend; at the budget cap, stop new work and alert (`NFR-07`).

---

## 13. API (MVP endpoints)

All under `/api/v1`, JSON, JWT auth, tenant-scoped. Routers in `app/api/`.

| Area | Endpoints |
| --- | --- |
| Onboarding | `POST /onboarding/draft` (website → draft), `GET /client` (profile + setup status), `PUT /client/profile`, `PUT /client/mode` |
| Integrations | `PUT /integrations/{provider}` (save + validate key), `GET /integrations`, `GET /integrations/{provider}/campaigns` |
| Campaign mapping | `GET /campaign-mappings`, `PUT /campaign-mappings` |
| Account | `GET /me`, `PUT /me/password` |
| Lists | `POST /uploads/leads` (CSV), `POST /uploads/suppressions` (customers, competitors, do-not-contact) |
| Leads | `GET /leads` (filters: status, score, source, channel), `GET /leads/{id}` (with brief, messages, history) |
| Review queue | `GET /review`, `POST /review/{message_set_id}/approve`, `POST /review/{message_set_id}/reject`, `PUT /review/{message_set_id}` (edit variables → re-run QA) |
| Replies | `GET /replies` |
| Reports | `GET /reports/interested`, `GET /reports/interested.csv`, `GET /dashboard/summary` |
| Users | `GET /users`, `POST /users/invite`, `PATCH /users/{id}` |
| Admin | `GET /admin/clients`, `GET /admin/costs` (platform admin only) |
| Webhooks | `POST /webhooks/heyreach/{client_id}`, `POST /webhooks/instantly/{client_id}` (secret header, no JWT) |
| Internal (not under `/api/v1`) | `POST /internal/auth/password`, `POST /internal/auth/google` (Next.js server only, `INTERNAL_API_KEY`; §11.1) |

The frontend uses a client generated from FastAPI's OpenAPI schema (`apps/web/lib/api/`). Regenerate it whenever API schemas change.

---

## 14. Testing

| Level | What | Tools |
| --- | --- | --- |
| Unit | Status transitions, scoring, dedupe, QA deterministic checks, dedupe keys, URL normalisation | pytest |
| Agent | Prompt → schema parsing with recorded OpenAI responses; no live calls in CI | pytest + fixtures |
| Provider | Adapters against recorded HeyReach / Instantly payloads | pytest + `respx` |
| Integration | Full pipeline with real Postgres + Redis and fake providers; webhook → stop other channel; tenant isolation | pytest + Docker Compose |
| Frontend | Components and key flows | Vitest + Playwright |

Must-have test scenarios:

- A reply on LinkedIn stops the email sequence, and vice versa.
- The same webhook delivered twice is processed once.
- A suppressed or unsubscribed lead is never pushed.
- A lead is never pushed twice to the same channel.
- QA catches seeded factual errors (fact not in brief, wrong company name).
- Client A cannot read or change client B's data through any endpoint.

`make check` = lint (ruff, eslint) + type check (mypy, tsc) + tests.

---

## 15. Configuration

Environment variables (see `.env.example`; never commit real values):

```
DATABASE_URL, REDIS_URL
OPENAI_API_KEY
MODEL_RESEARCH, MODEL_WRITING, MODEL_QA, MODEL_CLASSIFIER, MODEL_ONBOARDING
KMS_KEY_ID (or ENCRYPTION_KEY for local dev only)
AUTH_JWKS_URL or AUTH_PUBLIC_KEY_PATH, AUTH_AUDIENCE, INTERNAL_API_KEY
S3_BUCKET, S3_ENDPOINT
SENTRY_DSN, LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY
EMAIL_STAGGER_DAYS=2
LI_INVITE_MAX_CHARS=280
RESEARCH_CACHE_TTL_DAYS=7
RECONTACT_COOLDOWN_DAYS=90
CLASSIFIER_REVIEW_THRESHOLD=0.6
PUSH_BATCH_SIZE=100
APOLLO_USD_PER_CREDIT, VERIFIER_USD_PER_CHECK      # plan prices → cost_records
TRUST_SOURCE_VERIFIED_EMAILS=true
SOURCING_MAX_PER_RUN=500
VALIDATION_BATCH_SIZE=50
```

The web app (`apps/web/.env.local`) needs `API_URL`, `INTERNAL_API_KEY`, `AUTH_SECRET`, `AUTH_API_PRIVATE_KEY_PATH` (or `AUTH_API_PRIVATE_KEY`), `AUTH_API_AUDIENCE`, and optionally `AUTH_GOOGLE_ID` / `AUTH_GOOGLE_SECRET`.

Per-client settings (mode, score threshold, budgets, quotas) live in the database, not in environment variables.

---

## 16. Rules for AI coding agents

**Do**

- Keep changes inside the module the task names; follow the dependency rules in §5.
- Use the contracts exactly: `LeadStatus` and `transition()`, provider protocols, the variable names in §10.1, agent output schemas.
- Add or update tests in the same change; run `make check`.
- Add an Alembic migration for every model change.
- Use type hints everywhere; Pydantic for all data crossing a boundary.
- Read model names, limits and timings from config.
- When an external API detail is uncertain, check its current documentation and record a sample payload in `tests/fixtures/`.

**Do not**

- Do not call OpenAI, HeyReach, Instantly or any data provider in tests; use fakes and fixtures.
- Do not set `lead.status` directly or add statuses without updating §6.1.
- Do not add scraping of any site, or any new data source, without an explicit task.
- Do not log secrets, API keys or full message and reply text.
- Do not write queries without `client_id` scoping.
- Do not put prompts in services or routers.
- Do not build features marked "S" or "C" in the SRS unless asked.
- Do not change this file without being asked; propose changes instead.

---

## 17. Build order

Build in this order; each milestone ends with passing tests.

1. **Foundation** — repo, Docker Compose, config, DB session, Alembic, auth + `TenantContext`, base models (`clients`, `users`, `integrations`), tenant isolation test.
2. **Leads core** — `leads`, `lead_status_history`, `transition()`, suppressions, CSV upload, dedupe, scoring, leads API + list UI.
3. **Shared LLM layer** — `agents/llm/` with structured and web-research calls, retries, cost records.
4. **Onboarding** — drafter agent, profile and mode settings, integrations (save, validate, list campaigns), campaign mapping UI.
5. **Sourcing and validation** — Apollo adapter, email verifier adapter, validation task chain.
6. **Research agent** — port `research_agent.py`, company cache, briefs table.
7. **Writing + QA agents** — variables schema, deterministic checks, LLM QA, rewrite loop, review queue API + UI.
8. **Orchestrator** — HeyReach and Instantly adapters, push task, stagger, retry job.
9. **Webhooks** — endpoints, dedupe, processing, cross-channel stop, bounce and unsubscribe handling.
10. **Classifier and reporting** — classifier agent, reply routing, alerts, interested report + CSV, dashboard summary.
11. **Hardening** — close-finished-sequences job, budgets and quotas, monitoring, end-to-end test with a pilot client's sandbox campaigns.

---

## 18. Requirement traceability (MVP)

| SRS IDs | Location |
| --- | --- |
| ONB-01, ONB-03–07 | `api/onboarding.py`, `api/integrations.py`, `services/clients.py`, `apps/web/app/onboarding/` |
| ONB-02 | `agents/onboarding/` |
| SRC-01–03, SRC-05 | `providers/sources/`, `services/sourcing.py`, `tasks/sourcing.py` |
| VAL-01–05 | `services/validation.py`, `services/lead_intake.py`, `services/scoring.py`, `providers/verification/` |
| RES-01–05 | `agents/research/`, `models/company_research_cache.py` |
| WRT-01–05 | `agents/writing/` |
| QA-01–04 | `agents/qa/`, `api/review.py` |
| ORC-01–06 | `orchestrator/`, `tasks/push.py`, `worker.py` (beat) |
| WHK-01–06 | `api/webhooks/`, `services/webhook_processing.py` |
| CLS-01–03 | `agents/classifier/`, `services/reply_routing.py` |
| RPT-01–03 | `api/reports.py`, `apps/web/app/dashboard/` |
| ADM-01–03 | `api/admin.py`, `services/costs.py` |
| SEC-01–05 | `core/tenancy.py`, `core/crypto.py`, `core/audit.py`, `core/passwords.py`, `services/auth.py`, `api/internal_auth.py`, `apps/web/auth.ts`, `apps/web/app/api/backend/` |
| CMP-01–09 | `services/suppression.py`, `services/validation.py`, `agents/research/prompts.py`, provider push checks |
