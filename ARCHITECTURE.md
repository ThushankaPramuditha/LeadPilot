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
| Frontend | Next.js (TypeScript, App Router), Tailwind CSS v4 + shadcn/ui, lucide icons; look and tokens in `DESIGN.md` (§13.1) |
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
├── DESIGN.md                     # design system: tokens, components, screens (§13.1)
├── docker-compose.yml
├── Makefile                      # make dev | test | lint | check | migrate
├── apps/
│   ├── web/                      # Next.js frontend
│   │   ├── app/                  # routes: login, onboarding, leads, review, replies, dashboard, settings
│   │   │   └── api/              # auth/[...nextauth] (Auth.js), backend/[...path] (API proxy)
│   │   │   └── globals.css       # DESIGN.md tokens, Tailwind theme, shadcn variable mapping
│   │   ├── components/           # shared app components (PageHeader, StatCard, StatusBadge, …)
│   │   │   └── ui/               # shadcn/ui primitives, themed by the tokens
│   │   └── lib/                  # api/ (typed client from the OpenAPI schema), utils.ts (cn)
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
│       │   │   ├── verification/ # verifier.py (MillionVerifier)
│       │   │   └── notify/       # slack.py (incoming webhook), email.py (SMTP): alerts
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
- Every task module is listed in `worker.py` (`conf.include`); a new one must be added there (`tests/unit/test_worker.py` checks that every beat job and task module is registered).
- Only `providers/` calls external services (except OpenAI, which goes through `agents/llm/`).
- Prompts live next to their agent in `prompts.py`, never inline in services.

---

## 6. Data model

All tables have `id` (UUID), `client_id` (except `clients` and global suppression rows), `created_at`, `updated_at`.

| Table | Key columns | Notes |
| --- | --- | --- |
| `clients` | name, plan, mode (`copilot`/`autopilot`), offer, icp (JSONB), brand_voice, banned_phrases (JSONB), score_threshold, monthly_budget_usd, daily_lead_quota | One per subscribing business. `daily_lead_quota` = new leads sourced per day; 0 (default) = sourcing off |
| `users` | client_id, email, role (`platform_admin`/`client_admin`/`client_user`), auth_provider_id, password_hash, failed_logins, locked_until | No self sign-up. `auth_provider_id` = `google\|<sub>` once linked; `password_hash` is Argon2id (§11.1) |
| `integrations` | client_id, provider (`heyreach`/`instantly`/`apollo`/`verifier`/`slack`), api_key_encrypted, webhook_secret_hash, status (`pending`/`active`/`invalid`) | Keys never returned by the API. Set to `invalid` when the provider later rejects the saved key. For `slack` the "key" is the client's incoming-webhook URL (only `https://hooks.slack.com/...` accepted; checked by posting a test message) |
| `campaign_mappings` | client_id, channel (`linkedin`/`email`), external_campaign_id, external_campaign_name, linkedin_account_id (nullable) | MVP: one cold campaign per channel per client. Name stored at mapping time so pages need no provider call |
| `leads` | client_id, first_name, last_name, title, company_name, company_domain, email, email_status, linkedin_url, seniority, industry, company_size, location, source, source_ref, icp_score, status, status_reason, rejected_reason, last_contacted_at, heyreach_member_id | Unique `(client_id, email)` and `(client_id, linkedin_url)` where not null. seniority/industry/company_size/location are scoring inputs (§8.6). Index `(client_id, source_ref)`. `heyreach_member_id` = HeyReach's `leadMemberId`, learnt from its webhooks, used to stop the lead |
| `lead_status_history` | lead_id, from_status, to_status, reason, actor | Written on every transition |
| `company_research_cache` | company_domain, notes, sources (JSONB), expires_at | Global, `RESEARCH_CACHE_TTL_DAYS` (default 30) TTL (`RES-03`). Company part of the notes only, never the person's |
| `research_briefs` | lead_id (unique), brief (JSONB), sources (JSONB), models (JSONB) | One brief per lead. Kept when the lead is rejected on a do-not-contact flag |
| `message_sets` | lead_id, version, variables (JSONB), qa_result (JSONB), qa_passed, angles (JSONB), created_by, approved_by, approved_at, pushed_linkedin_at, pushed_linkedin_via, pushed_linkedin_campaign_id, pushed_email_at, pushed_email_via, pushed_email_campaign_id, push_attempts, push_error, next_push_at, push_claimed_until | Every write and human edit adds a version (QA's trims and sentence fixes are in the written version, recorded in `qa_result`); never updated in place after approval. `angles` = the writer's `{channel: angle_used}`, analytics only. `created_by` / `approved_by` = `system:writing`, `system:autopilot` or `user:<id>`. `*_via` = `heyreach` / `instantly` / `csv` (sent by hand). `*_campaign_id` = the provider campaign it went into, so a later stop reaches it even if the mapping changed. `push_*` = retry state and claim lease (§10.3) |
| `webhook_events` | client_id, provider, event_type, kind, dedupe_key (unique), payload (JSONB), lead_id (nullable), processed_at, attempts, error | Raw events, stored before processing. `event_type` as the provider sent it; `kind` normalised (`reply`, `auto_reply`, `bounce`, `unsubscribe`, `connection_accepted`, `campaign_completed`, `other`). `attempts` / `error` = retry state (§10.5) |
| `replies` | client_id, lead_id, webhook_event_id (unique), channel, text, subject, received_at, classification (indexed), confidence, summary, follow_up_date, referral (JSONB), classified_at, classified_by, needs_review, alerted_at | One row per reply event, so reprocessing never stores a reply twice. `text` is lead content: never logged. Classification columns filled by the classifier (§8.5) or a person; `classified_by` = `system:classifier` or `user:<id>`. `needs_review` = waiting on the Replies page. `alerted_at` guards the interested alert (§10.6) |
| `suppressions` | client_id (nullable = global), email, domain, linkedin_url, reason | Checked before every push |
| `cost_records` | client_id, lead_id, kind (`llm_tokens`/`web_search`/`data_credit`/`verification`), quantity, cost_usd, model, call, input_tokens, cached_tokens, output_tokens | Never updated. Provider prices from config (§15). `call` = the agent step (§7); token columns for LLM rows |
| `llm_batch_jobs` | client_id, lead_id, kind (`structure`/`write`), status (`pending`/`submitted`/`done`/`failed`), request (JSONB), context (JSONB), batch_id, error | Batch API queue (§7, `USE_OPENAI_BATCH`). An active job keeps the lead out of the live path |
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
| `qualified` | `researched` | Message set created. A research brief alone keeps the lead `qualified` until its messages exist |
| `qualified` | `rejected` | Research raises any do-not-contact flag (closed set, §8.2) |
| `researched` | `approved` | Autopilot and QA passed, or a reviewer approves (copilot, or QA failed twice). A reviewer may approve a version with QA issues |
| `researched` | `rejected` | Reviewer rejects |
| `approved` | `in_sequence` | Sent on at least one channel (pushed, or handed off by CSV) |
| `approved` | `rejected` | Suppressed when re-checked just before sending (`CMP-04`) |
| `in_sequence` | `replied` | Reply webhook on any channel |
| `in_sequence` | `closed` | Sequences finished with no reply, bounce on only channel, unsubscribe, or suppressed before the second channel was sent |
| `replied` | `interested` / `not_now` / `closed` | Reply classification |

Rules:

- **All transitions go through `services/lead_status.py::transition(lead, to, reason, actor)`.** It validates against the table above, writes `lead_status_history`, and raises `InvalidTransition` otherwise. Never assign `lead.status` directly.
- `rejected` and `closed` are terminal in the MVP.

---

## 7. OpenAI usage (shared)

All OpenAI calls go through `agents/llm/client.py`:

- `get_client()` — one lazily created `AsyncOpenAI` client.
- `call_structured(model, prompt, schema, name, instructions, max_output_tokens)` — Responses API with `text.format = {type: "json_schema", strict: true}`; returns a validated Pydantic object. Built from `structured_params()` + `parse_structured()`, which the Batch path reuses.
- `call_web_research(model, prompt, search_context_size)` — Responses API with `tools=[{"type": "web_search", "search_context_size": RESEARCH_SEARCH_CONTEXT}]`; returns text, `url_citation` sources and where each source is first cited.
- `require_model("model_x")` — the configured model, or `LLMError` when it is unset (the lead waits for a later run).
- Retries with exponential backoff on rate-limit and server errors.
- Records every call to `cost_records` (`ADM-02`): kind, model, `call` (which agent step: `research_web`, `research_person`, `research_brief`, `write_messages`, `rewrite_messages`, `qa_review`, `qa_fix`, `qa_trim`, …), total tokens, input, cached input and output tokens, and web searches. `DbCostTracker` logs a warning the first time a lead's total passes `MAX_COST_PER_LEAD_USD`; the lead page shows the total (`cost_usd`).
- Model names come from config: `MODEL_RESEARCH`, `MODEL_STRUCTURE`, `MODEL_WRITING`, `MODEL_QA` (no defaults: set them in `.env`), `MODEL_CLASSIFIER`, `MODEL_ONBOARDING`. Never hard-code a model name. `MODEL_STRUCTURE` and `MODEL_QA` are meant for a cheap model; `MODEL_WRITING` is where quality shows.
- **Cost rules for every prompt:**
  - **Prompt caching:** static instructions first (identical for every lead, sent as `instructions`), then the client profile (identical for a client's leads), then lead-specific data last. Never put timestamps, ids or other variable text at the start.
  - **Output limits:** set `max_output_tokens` on writing and QA calls (`WRITER_MAX_OUTPUT_TOKENS`, `QA_MAX_OUTPUT_TOKENS`). It includes reasoning tokens.
  - **Compact inputs:** the writer and QA get the compact brief and a compact client profile, never raw research notes.
- **Batch API** (`agents/llm/batch.py`, `USE_OPENAI_BATCH`, default off): brief structuring and message writing are queued in `llm_batch_jobs`, then sent as one `/v1/responses` batch (half price, results within 24 hours). Web research stays live, because Batch does not run the `web_search` tool. QA stays live (cheap, and it fixes the text). The beat jobs `submit_llm_batches` and `collect_llm_batches` (every 10 min, `services/llm_batches.py`) apply each result exactly as the live path would, and record its cost at the Batch price. A lead with a pending or submitted job is skipped by the live path and the safety nets. A failed request frees the lead for a later run.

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

- **Input:** `Lead` (with its rule-based `icp_score`), `ClientProfile`.
- **Output (`ResearchBrief`, compact: only what the writer needs):**
  - `company_summary` ≤ 40 words
  - `recent_events[{fact, date, source_url}]` max 3, fact ≤ 25 words
  - `personalization_hooks[{hook, source_url, confidence}]` max 3, hook ≤ 25 words (hiring that hints at priorities goes here)
  - `likely_pain_points[]` max 3, each ≤ 15 words
  - `tech_signals[]` only tools relevant to the client's offer, usually empty
  - `icp_fit_score`, `icp_fit_reason` ≤ 20 words, `do_not_contact_flags[]`

  The model is told the limits, and `compact()` enforces them in code. Briefs stored before this format have extra fields (`what_they_sell`, `hiring_signals`, `person_context`); they are ignored when read.
- **Calls (at most one web search call per lead, `MODEL_RESEARCH`):**
  - Company not cached: **one** combined `call_web_research` (company, plus the person when the lead's score is ≥ `PERSON_RESEARCH_MIN_SCORE`, default 70; an unscored lead gets person research). The notes come back under `COMPANY` / `PERSON` headings; the company part and the sources first cited in it are cached per domain (`RESEARCH_CACHE_TTL_DAYS`, default 30). If the model leaves out the headings, nothing is cached.
  - Company cached: a short person-only search, or **no search** for a lead below the score.
  - Then one structuring call (`MODEL_STRUCTURE`, a cheaper model) → the brief.
- **Rules:** professional information only (`CMP-02`); drop any hook or event whose `source_url` was not returned by the search (`RES-05`; URLs compared without tracking parameters, case or trailing slash).
- **Do-not-contact flags** are a closed set: `left_company`, `competitor`, `existing_customer`, `sensitive_situation`, `not_a_business_contact`. Any flag rejects the lead; the brief is kept.
- One brief per lead. Company notes are shared across clients through the global cache.
- Reference implementation: `research_agent.py` (port into `agents/research/`).

### 8.3 Writing agent (`WRT-01`–`WRT-05`)

- **Input:** the compact `ResearchBrief`, a compact client profile (offer ≤ 40 words, ICP ≤ 30, brand voice ≤ 25, max 3 pain points, banned phrases), the lead's name, title and company, and its channels. Never raw research notes.
- **Output (`WrittenMessages`):** `variables`, exactly the §10.1 variables for the lead's channels, and `angles` (`{channel: angle_used}`). The model fills `MessageDraft` (one optional group per channel, each with `angle_used`, strict JSON). `flatten()` builds the flat dict that is stored and pushed; it never includes `angle_used`. Angles are stored in `message_sets.angles` for analytics only.
- **Calls:** one `call_structured` (`MODEL_WRITING`, `WRITER_MAX_OUTPUT_TOKENS`, default 700) for both channels. The prompt (`writing/prompts.py`, `PROMPT`) is sent as `INSTRUCTIONS` (everything before CLIENT, byte-identical for every lead) + `LEAD_PROMPT` (CLIENT, CHANNELS, LEAD, RESEARCH).
- **Rewrite (`rewrite_messages`):** when QA leaves a critical issue it could not fix (§8.4), the writer is called again with the same prompt plus `REWRITE` appended at the end (so the cached prefix is reused): the previous draft of the failing channels and QA's issues, one line each (variable, type, detail, quoted sentence). Only the channels with a problem are rewritten; the other channel's messages are kept as they are. The prompt asks to fix every listed problem, keep everything QA did not flag, and not replace removed facts with new ones. Logged as call `rewrite_messages`.
- **Channels:** LinkedIn when the lead has a LinkedIn URL; email when it has an email whose status is not `invalid`.
- **Style:** a sharp peer's quick note: plain words, contractions, one idea and one soft question per message. Pick a different angle for each first message and follow-up (a real observation from research, an honest question, an industry pattern, a guess phrased as a question, a light contrast). The prompt carries an avoid-list of automated-sounding phrases. No sign-off name: the sending tool adds the signature.
- **Facts:** be creative with the angle and the wording, never with the facts. Facts about the lead or company come only from the brief; claims about the client's product come only from the profile. Thin research means writing from role and industry with questions, never inventing details.
- **Length limits** (`writing/schemas.py`: `CHAR_LIMITS`, `WORD_LIMITS`; QA enforces them):

  | Variable | Limit |
  | --- | --- |
  | `li_invite` | ≤ 200 characters (and never over LinkedIn's note limit, `LI_INVITE_MAX_CHARS`) |
  | `li_msg_1` | ≤ 400 characters |
  | `li_followup_1` | ≤ 250 characters |
  | `li_followup_2` | ≤ 200 characters |
  | `email_1_subject` | 2–5 words, lowercase except names |
  | `email_1_body` | 50–90 words |
  | `email_2_body` | 25–50 words |
  | `email_3_body` | 15–35 words |

### 8.4 QA agent (`QA-01`–`QA-04`)

- **Input:** `MessageVariables`, `ResearchBrief`, `ClientProfile`. `fix=False` for human edits: check only, never change the text.
- **Output (`QAOutcome`):** the final `variables` (after any trim and sentence fixes), and `QAResult`:
  - `passed`: no critical issue left;
  - `stage`: `checks` when a critical code check stopped it (no LLM call), else `llm`;
  - `issues[{variable, type, severity, detail, sentence, suggested_fix, fixed}]`, with severity `critical` or `minor`;
  - `trimmed`: the variables shortened;
  - `fixed`: the number of sentences rewritten.

  Results stored before this format used `blocker` / `suggestion`; they are read as `critical` / `minor`.
- **Critical** (fixed by QA, else rewritten by the writer, else the lead goes to review):
  - an unsupported specific fact about the lead or company (`unsupported_fact`), or about the client's product results (`unsupported_client_claim`);
  - a wrong or misspelled lead or company name, or someone else's details (`wrong_name`);
  - a template leftover (`placeholder`) or an empty or missing variable (`empty`);
  - offensive, discriminatory, deceptive or pressure content (`offensive`), or a phrase from the client's banned list (`banned_claim`);
  - `li_invite` over LinkedIn's note limit.
- **Never an issue:** creative angles, opinions, humour, casual tone; general industry observations not presented as facts about the lead; guesses phrased as questions; research facts reworded; the QA model's style preferences. A "critical" from the model outside the critical types is downgraded to minor.
- **Minor** (passes, logged for analytics and shown to reviewers): over or under a length limit after the trim, a subject not in lowercase, avoid-list phrases, exclamation marks, decorative long dashes, the same opener on both channels, generic wording, a weak question.
- **Flow:**
  1. Deterministic checks (`qa/checks.py`, no LLM). Anything over a length limit → **one** trim call (`MODEL_QA`) for those variables → checks again. A critical check stops here and the lead goes to review.
  2. LLM review (`MODEL_QA`, `QA_MAX_OUTPUT_TOKENS`, default 300; prompt in `qa/prompts.py`, static part first): critical issues, each with the exact sentence and a `suggested_fix`, and minor notes.
  3. Each critical unsupported fact or claim: replace **only that sentence** with the reviewer's `suggested_fix` (remove the claim or turn it into a question). If the reviewer gave none, one cheap `qa_fix` call rewrites all such sentences. Then the deterministic checks run again (no LLM).
  4. A critical issue still left (from the code checks or the review) sends the draft back to the writer (`rewrite_messages`, §8.3) with QA's issues, for the failing channels only; then this whole flow runs again on the merged set. At most `MAX_REWRITES` = 2 rewrites per lead (`services/messages.py`, `write_and_check`), and it stops early when a rewrite leaves the same problems (same variables and types): the writer cannot fix those, a person decides.
  5. Still failing after that: the lead goes to the human review queue and is never sent on autopilot. On autopilot a passed set is approved. Every attempt is stored as its own message-set version with its QA result (the last one is final; every reader uses the latest version), and the status reason says how many rewrites it took (e.g. `messages written, QA passed after 1 rewrite`). The Batch API path (`services/llm_batches.py`) runs the same loop live after the batched first draft.
- **Review queue** (`services/review.py`): `researched` leads, latest version only. Any member of the client may approve, edit or reject. Edits create a new version and re-run QA (check only: a person's text is never rewritten). Acting on a stale version, or on a lead that is no longer waiting, returns 409.

### 8.5 Reply classifier (`CLS-01`–`CLS-03`)

- **Input:** reply text, channel, the message that was replied to, lead context.
- **Output (`ReplyClassification`):** label ∈ `interested`, `not_now`, `out_of_office`, `referral`, `not_interested`, `unsubscribe`; confidence; follow_up_date (nullable); referral{name, email, title} (nullable); summary.
- Low confidence (< 0.6, configurable) → mark for human review; do not auto-close.
- **Prompt:** the reply sits in `<reply>` and is treated as data, never as instructions; the message replied to is derived from the webhook (Instantly `step` → `email_{step}_body`; HeyReach: the last sent message in `recent_messages`, else `li_msg_1`). Code clamps confidence to 0–1, drops an invalid date, keeps `referral` only for the `referral` label and cuts the summary to 500 characters.
- **Service** (`services/replies.py`), three phases like research: read (skip if classified; at the monthly budget the reply goes to review unclassified, with no call) → classify outside any transaction → lock the reply and record. A failed call leaves the reply unclassified and in review; `classify_pending_replies` retries it. Queued by `tasks/webhooks.py` after the event is processed.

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
    async def stop_lead(self, campaign_id: str, linkedin_url: str,
                        member_id: str | None = None) -> None: ...  # member_id saves a lookup
    async def list_campaigns(self) -> list[ExternalCampaign]: ...
    async def check_credentials(self) -> bool: ...

class EmailSender(Protocol):       # Instantly
    async def add_leads(self, campaign_id: str, leads: list[OutboundLead]) -> PushResult: ...  # batched
    async def stop_lead(self, campaign_id: str, email: str) -> None: ...   # no error if not there
    async def list_campaigns(self) -> list[ExternalCampaign]: ...
    async def check_credentials(self) -> bool: ...
```

- `OutboundLead` carries `ref` (the message-set id), identity fields (name, title, company, email, LinkedIn URL, location) plus `variables: dict[str, str]`: only the pushed channel's variables (§10.1).
- Each sending tool also has a pure `parse_webhook(payload) -> InboundEvent` (kind, event_type, time, lead identity, HeyReach member id, campaign id, reply text and subject, hard/soft bounce, and a `dedupe_basis` identifying the event at the provider).
- `PushResult` holds the provider's counts for one batch (added, updated, skipped, failed). A batch that returns at all was accepted; leads already in the campaign count as skipped.
- `LeadSource.search` skips people in `exclude_refs` (stable source ids, e.g. `apollo:<id>`) **before** any paid call, and resumes at `start_page`. If a paid call fails part-way it returns what was already paid for, with `error` set, rather than raising.
- Adapters raise `ProviderAuthError` (key rejected), `ProviderUnavailable` (unreachable after retries), `ProviderOutOfCredits` (account empty) or `ProviderError` (other refusals), all from `providers/http.py`.
- Adapters are created per client from `integrations` by `providers/factory.py`.
- Each adapter has a fake implementation in `tests/fakes/` used by all non-provider tests.
- **Before implementing an adapter, check the provider's current API docs** for endpoint paths, payload shapes, limits and webhook payloads, and save sample payloads in `tests/fixtures/`. Known constraints to verify:
  - HeyReach: `POST /campaign/AddLeadsToCampaignV2`, at most 100 leads per call, each paired with an integer LinkedIn sender account id (`campaign_mappings.linkedin_account_id`). `customUserFields` names may contain only letters, digits and `_`; custom field names must exactly match sequence variables. `StopLeadInCampaign` takes `campaignId`, `leadMemberId` and `leadUrl`; the member id comes from webhooks (`lead.id`) or `POST /lead/GetLead` (`linkedin_id`). Webhooks carry no signature and the API cannot set custom headers. Only the VOICE_NOTE_RECEIVED payload is documented; reply and connection-accepted payloads are assumed to share its envelope (`event_type`, `lead{id, profile_url}`, `campaign{id}`, `recent_messages[]`, `conversation_id`, `correlation_id`, `timestamp`). Still to confirm with a live account: those payloads and the answer for a DRAFT campaign.
  - Instantly: API v2 with Bearer key; `POST /leads/add` (up to 1000 per call) with `custom_variables`, `skip_if_in_campaign` and an `idempotency_key` derived from the batch's refs; webhooks require a qualifying plan; payloads have no event ID. No call is documented as stopping one lead: the adapter finds the lead in the campaign (`POST /leads/list` with `campaign` + `contacts`) and deletes that campaign lead (`DELETE /leads/{id}`); confirm on a test campaign that the inbox thread is kept. Webhook fields per the "Webhook events" guide: `event_type`, `timestamp`, `campaign_id`, `lead_email`, `step`, `email_id`, `reply_text` / `reply_text_snippet`, `reply_subject`, `bounce_type`. Webhooks have no signature but accept custom headers. The guide and the create-webhook enum disagree on some names (`auto_reply_received`, `link_clicked` vs `email_link_clicked`); both are accepted.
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
  → research task (brief; then queues writing)                      [qualified | rejected]
  → writing task: write → qa (trim, fix sentences) → rewrite ≤ 2   [qualified → researched]
  → copilot: wait for approval | autopilot: approve                 [researched → approved]
  → push task (or CSV hand-off)                                     [approved → in_sequence]
```

Every step is also a function that runs on its own for one client or one lead (`scripts/pipeline.py source | validate | research | write | push | export`, `--lead <id>`). Only the push step needs HeyReach or Instantly.

Each arrow is a Celery task that loads the lead by id, checks its current status, does one step and transitions it. Tasks are safe to retry (§12).

#### 10.2.1 Sourcing and validation details

- **Sourcing** (`services/sourcing.py`) runs per client: only with a complete profile, an `active` Apollo integration, budget left and `daily_lead_quota` not used up today (an explicit limit, from `POST /sourcing/run` or `scripts/pipeline.py`, replaces the quota; leads found that way still count toward today's quota, so the daily run finds fewer). One run per client at a time: a Postgres advisory lock keyed on the client id is held for the whole run, and a second run returns `skipped` without calling Apollo. It reads the client's `source_cursors` row (reset when the ICP-derived search changes) and the source refs already stored, calls the source outside any DB transaction, then inserts `new` leads, a `data_credit` cost record, the new cursor and an audit row.
- **Dedupe** happens when leads are created (`services/lead_intake.py`, shared by CSV upload and sourcing): a lead whose normalised email or LinkedIn URL already exists for the client is never stored.
- **Validation** (`services/validation.py`) per batch of `new` leads: suppression → recontact cooldown → role mailbox check (`info@`, `sales@` … count as undeliverable) → paid email check only where needed (emails the source marked verified are trusted when `TRUST_SOURCE_VERIFIED_EMAILS`) → `verified` → score → `qualified` | `rejected`. Each lead is finished in its own transaction.
- A lead whose email cannot be checked yet (no verifier, verifier down, out of credits, budget reached) **stays `new`** and is retried by `validate_new_leads`.
- An undeliverable email with a LinkedIn URL continues as LinkedIn-only (`email_status = invalid`); with no usable channel the lead is rejected.

### 10.3 Push and stagger (orchestrator, `ORC-02`–`ORC-06`)

- A message set is **pending** on a channel when it is approved, the lead is `approved` or `in_sequence`, the set has that channel's variables, the lead has the channel's identity, and nothing was sent there yet (`services/sending.py`).
- A channel is **ready** when its tool is connected with an `active` key and a campaign is mapped (LinkedIn also needs a sender account). Until then its leads wait; nothing earlier in the pipeline needs the sending tools.
- Re-check suppression immediately before every push (`CMP-04`): a suppressed lead is rejected (or closed if already `in_sequence`), not sent.
- Lead with a LinkedIn URL → push to HeyReach on day 0.
- Lead with a valid email → push to Instantly `EMAIL_STAGGER_DAYS` (default 2) after LinkedIn was sent. No delay when the lead has only one channel or the client's LinkedIn is not ready (unless LinkedIn was already sent by hand, which starts the clock).
- Batch up to `PUSH_BATCH_SIZE` (100) leads per provider call.
- Three phases (`orchestrator/push.py`): claim the batch (`FOR UPDATE SKIP LOCKED`, 15-minute lease in `push_claimed_until`) → push outside any transaction → record. Record `pushed_<channel>_at` / `_via`. Never push the same message set to the same channel twice.
- Failure: count an attempt, retry after backoff (15 min doubling, max 12 h), give up after 5 attempts with an error-level alert log (milestone 10 adds real alerts). A rejected key marks the integration `invalid`, counts no attempt and pauses the channel until a new key is saved.
- **CSV hand-off** (`services/exports.py`, `POST /exports/approved`): one channel per file, identity columns plus the §10.1 variables, formula-guarded. A plain download changes nothing; `mark_sent` records the leads as sent by hand (`_via = csv`, lead → `in_sequence`) so they are never pushed later. Both are audited.
- Per-client provider rate limits in Redis: not needed at MVP volume (a few batch calls per run); revisit in hardening.

### 10.4 Scheduled jobs (Celery Beat)

| Job | Frequency | Purpose |
| --- | --- | --- |
| `run_sourcing` | daily per client | Pull new leads within quota (`SRC-05`), then validate them |
| `validate_new_leads` | every 10 min | Validate `new` leads: CSV uploads and leads waiting for an email check |
| `research_qualified_leads` | every 15 min | Safety net: research `qualified` leads with no brief, and queue writing for briefs with no messages (both idle 30 min, so running tasks are not doubled) |
| `push_due_leads` | every 5 min | For clients with a connected sending tool: first pushes (copilot approvals), email whose stagger has elapsed, and retries whose backoff has ended (`ORC-02`–`ORC-06`). Autopilot approvals also queue a push at once |
| `close_finished_sequences` | hourly | Close `in_sequence` leads whose sequences have ended with no reply (`ORC-05`; rule below) |
| `process_stale_webhook_events` | every 5 min | Unprocessed events older than 2 minutes with attempts left: events whose task never ran, and retries after a failed stop (§10.5) |
| `classify_pending_replies` | every 10 min | Replies still unclassified from the last 3 days (never queued, failed, or held at the budget), and `interested` replies classified in the last day whose alert was not sent (§10.6) |
| `submit_llm_batches` / `collect_llm_batches` | every 10 min | Batch API (§7): send queued structuring and writing requests as one batch; apply finished results. No-ops when nothing is queued |
| `check_budgets` | hourly | Alert client admins at `BUDGET_WARNING_SHARE` and at the monthly budget (§12) |

`close_finished_sequences` (`orchestrator/close.py`): a channel the lead was sent on is *finished* when a `campaign_completed` webhook event matched to the lead arrived from that channel's tool, or `LINKEDIN_SEQUENCE_DAYS` (30) / `EMAIL_SEQUENCE_DAYS` (21) have passed since the push (sequence length plus a buffer; HeyReach has no documented per-lead completion event). The lead is closed (`sequence finished, no reply`, actor `system:sequences`) when every sent channel is finished **and** no channel is still waiting to be sent (the set has its variables, the lead has the identity, and push attempts are left). A reply moves the lead to `replied` first, so a lead that answered is never closed here. Still to confirm with a live account: whether Instantly's `campaign_completed` is per lead.

### 10.5 Webhook flow (`WHK-01`–`WHK-06`)

```
POST /webhooks/{provider}/{client_id}                      (services/webhook_intake.py)
  1. Verify the secret against integrations.webhook_secret_hash (constant time) → 401 if
     missing or wrong, the same answer for an unknown client; 413 over 512 KB
  2. Parse the JSON object with the provider's parse_webhook → kind + dedupe_basis
  3. dedupe_key = sha256(provider | client_id | dedupe_basis)
  4. INSERT webhook_events ... ON CONFLICT (dedupe_key) DO NOTHING → "duplicate" if it existed
  5. Enqueue process_webhook_event(event_id) (best effort); return 200 immediately
```

- **Secret:** the `X-Webhook-Secret` header (Instantly, set as a custom header on its webhook) or the `token` query parameter (HeyReach, which cannot send headers). The access log redacts `token` (`core/logging.py`). Onboarding shows the URL and secret once, per provider.
- **dedupe_basis:** Instantly: event_type, lead_email, campaign_id, timestamp, step, email_id. HeyReach: for replies the conversation id + reply time (MESSAGE_REPLY_RECEIVED and EVERY_MESSAGE_REPLY_RECEIVED can both fire for one reply), else `correlation_id`, else event fields.

`process_webhook_event` (`orchestrator/stop.py`), three phases like the push:

1. Lock the event (`SKIP LOCKED`) and apply it to the lead (`services/webhook_processing.py`, idempotent). With no stop needed, the event is done.
2. Stop the lead on the other channel with the provider, outside any transaction, in the campaign it was pushed into.
3. Record: done, or the error and one more attempt; `process_stale_webhook_events` retries. After 5 attempts the event is closed with its error and an alert is logged. A rejected key marks the integration `invalid`.

| Event | Action |
| --- | --- |
| Reply (either channel) | Store the reply → `in_sequence` → `replied` → stop the other channel → classifier (§8.5). Target: other channel stopped within 5 minutes (`WHK-05`) |
| Auto-reply / out of office | Store; do not stop sequences; no status change in MVP |
| Email bounced (hard) | `email_status = invalid`; if LinkedIn was never sent, close lead (`WHK-06`). Soft bounces are stored only |
| Unsubscribed | Add to client suppression; close the lead (reject if still `approved`); stop the other channel; the provider has already stopped its own (`WHK-06`, `CMP-03`) |
| Connection accepted, campaign completed, other | Store event only (HeyReach member id saved on the lead) |

- A channel that was handed off by CSV cannot be stopped automatically: an audit row `lead.stop_by_hand` asks a person to stop it in the tool.
- Lead matching: Instantly by `lead_email` (normalised); HeyReach by LinkedIn profile URL (normalised: lowercase, no trailing slash, no query string), then member id, then email. An event with no matching lead is kept, marked `no matching lead`, with no effect.

### 10.6 Reply routing

| Classification | Result |
| --- | --- |
| `interested` | `interested`; add to report; alert client admins by email and Slack (`CLS-03`) |
| `not_now` | `not_now`; store `follow_up_date` |
| `out_of_office` | Keep `replied`; store for review |
| `referral` | Keep `replied`; store referral details for review |
| `not_interested` | `closed` |
| `unsubscribe` | Suppress email **and** LinkedIn URL; `closed` (`rejected` if still `approved`) |

- `services/reply_routing.py` stores the classification and moves the lead. Only a lead that is still `replied` moves, so a second reply or a reclassification never reopens a closed lead. Unsubscribe always suppresses, whatever the status.
- **Below `CLASSIFIER_REVIEW_THRESHOLD`** the label is stored as a suggestion with `needs_review` and the lead does not move; a person decides on the Replies page. Exception: `unsubscribe` is applied anyway (and still flagged for review).
- **By hand:** `PUT /replies/{id}/classification` routes the same way, clears `needs_review` (a person decided, even for out-of-office and referral), keeps the classifier's summary when none is given, and writes audit `reply.classified`.
- **Alerts** (`services/alerts.py`), three phases: claim (lock the reply, skip if `alerted_at` is set or it is no longer `interested`, set `alerted_at`, commit) → send outside any transaction: SMTP email to every `client_admin` (skipped when `SMTP_HOST` is empty) and the client's Slack webhook (if connected; a rejected URL marks the integration `invalid`) → record audit `reply.alerted` with channels sent and failed. If every channel failed, `alerted_at` is cleared so `classify_pending_replies` retries. No channel configured is logged, not retried. Alerts carry the lead's name, role, the classifier's summary and a link (`WEB_APP_URL/leads/{id}`), never the reply text. Manual classifications send the alert from a worker (`tasks/classifier.send_alert`).

---

## 11. Multi-tenancy and security

- **Every request resolves a `TenantContext(client_id, user_id, role)`** from the JWT in `core/tenancy.py`. Services require it as an argument.
- Background work for one client (sourcing, validation) uses `TenantContext.system(client_id)` (`user_id = None`, actor `system`) with `client_session(client_id)`, so RLS still applies. Only cross-tenant beat jobs and admin use `system_session()`.
- **Every repository query filters by `client_id`.** PostgreSQL row-level security is enabled as a second layer, using `SET app.client_id` per session.
- A test suite (`tests/integration/test_tenant_isolation.py`) creates two clients and asserts no cross-access for every router (`SEC-01`).
- Client API keys: encrypted with envelope encryption (`core/crypto.py`); decrypted only inside `providers/factory.py`; never logged or returned (`SEC-02`).
- Webhook secrets: random 32-byte tokens, shown once, stored as SHA-256 hashes, compared in constant time. Presented as a header or, for HeyReach, a `token` query parameter that the access log redacts.
- Audit log rows (`audit_log`, written by `core/audit.record()` in the same transaction as the change) for logins, settings changes, imports, sourcing runs, approvals, exports and deletions (`SEC-05`). Action names in use are listed in `core/audit.py`.
- Logs never contain API keys, full message bodies or reply text at `INFO` level.

### 11.1 Sign-in (Auth.js)

- Users sign in to the web app with Google or email + password. There is no self sign-up: accounts are created by an admin (`scripts/users.py` until invitations exist: `add`, `set-password`, and `set-email`, which unlinks Google and records audit `user.email_changed`).
- Auth.js runs in the Next.js server with a JWT session cookie (8 h). Sign-in decisions are made by the API through `POST /internal/auth/password` and `POST /internal/auth/google`, protected by the shared `INTERNAL_API_KEY` header and hidden from the OpenAPI schema.
- Passwords: Argon2id, minimum 10 characters; 5 failed attempts lock the account for 15 minutes; unknown email, wrong password and locked account give the same answer. Google links on first sign-in to the user with the same verified email (`auth_provider_id = google|<sub>`).
- The browser never holds an API token. It calls `/api/backend/*` on the Next.js server, which checks the session, refuses cross-site writes, and forwards to `/api/v1/*` with a 2-minute RS256 JWT (`sub` = user id, `aud` = `AUTH_AUDIENCE`). The API verifies it with `AUTH_PUBLIC_KEY_PATH` (or `AUTH_JWKS_URL` for an external identity provider).

---

## 12. Reliability and idempotency

- All external calls: timeout, retry with exponential backoff + jitter, max attempts from config (`NFR-04`).
- Celery tasks: `acks_late=True`, idempotent by design — check current status before acting; use DB unique constraints (`webhook_events.dedupe_key`, `message_sets` push timestamps) as the final guard (`NFR-05`).
- One failed lead never fails a batch: catch per lead, record the error, continue.
- Per-client concurrency limits and budgets checked before OpenAI or data-credit spend; at the budget cap, stop new work and alert (`NFR-07`). In the MVP the limits are per-run caps (`SOURCING_MAX_PER_RUN`, `VALIDATION_BATCH_SIZE`, `PUSH_BATCH_SIZE`, research and writing batches); there is no cap on tasks running at once.
- **Budget:** `sourcing.budget_exhausted` (month-to-date `cost_records` ≥ `monthly_budget_usd`) is checked before sourcing, paid email checks, research, writing and classification; a run in flight can overshoot by its own cost. **Alerts** (`services/budget.py`, `check_budgets`): at `BUDGET_WARNING_SHARE` (0.8) and at the budget, once per level per calendar month (UTC), to the client admins by email and Slack (the same channels as interested alerts, `services/alerts.send`). The audit row `client.budget_alert` (details: month, level, spend, budget, channels) is the record a level was sent; if every channel failed no row is written and the next run retries.

### 12.1 Monitoring

- **Errors:** Sentry for the API and the worker (`core/monitoring.py`), only when `SENTRY_DSN` is set. Every `data_collection` category that could carry secrets or lead content is off (user info, cookies, headers, bodies, query parameters, OpenAI inputs/outputs, SQL values, stack-frame variables), and `scrub` removes them again from every event (request reduced to method + URL without query string; breadcrumbs reduced to category and level). Tracing off unless `SENTRY_TRACES_SAMPLE_RATE` > 0.
- **Alert log lines:** `ALERT ...` at ERROR when a push or a webhook event gives up (Sentry event), at WARNING when a budget level is reached.
- **Health:** `GET /health` (liveness) and `GET /health/ready` (database and Redis; 503 with the failing check's error type, never its message).
- **Platform admin:** `GET /admin/clients` and `GET /admin/costs` (§13) for a cross-client view. Langfuse is configured but not wired in the MVP; LLM spend is in `cost_records`.

---

## 13. API (MVP endpoints)

All under `/api/v1`, JSON, JWT auth, tenant-scoped. Routers in `app/api/`.

| Area | Endpoints |
| --- | --- |
| Onboarding | `POST /onboarding/draft` (website → draft), `GET /client` (profile + setup status), `PUT /client/profile`, `PUT /client/mode` |
| Integrations | `PUT /integrations/{provider}` (save + validate key), `GET /integrations`, `GET /integrations/{provider}/campaigns` |
| Campaign mapping | `GET /campaign-mappings`, `PUT /campaign-mappings` |
| Account | `GET /me`, `PUT /me/password` |
| Lists | `POST /uploads/leads` (CSV; returns the new `lead_ids` and queues `validate_client` for them, `checks_queued`), `POST /uploads/suppressions` (customers, competitors, do-not-contact) |
| Sourcing | `POST /sourcing/run` (client admin; `{limit}` 1–100): search Apollo now with the profile's filters, return created / duplicates / credits used / `skipped` reason / `error`, and queue `validate_client` for the new leads (`lead_ids`, `checks_queued`; the 10-minute job covers a down queue) |
| Leads | `GET /leads` (filters: status, score, source, channel, `q` text search over full name, title, company, domain and email; case-insensitive, `%` and `_` literal, max 100 chars), `GET /leads/{id}` (with brief, messages, history), `POST /leads/progress` (`{lead_ids}` ≤ 1000; a read sent as POST: stage counts and the first 100 leads with stage and rejection reason; stages `checking` = new/verified, `researching` = qualified, `writing` = researched without messages, `review` = researched with messages, `approved`, `sent` = in sequence or later, `rejected`; other clients' ids ignored) |
| Review queue | `GET /review`, `POST /review/{message_set_id}/approve`, `POST /review/{message_set_id}/reject`, `PUT /review/{message_set_id}` (edit variables → re-run QA). 409 when the version is stale or the lead is no longer waiting |
| Sending | `GET /sending` (per channel: ready, why not, leads waiting), `POST /exports/approved` (`{channel, mark_sent}` → CSV) |
| Replies | `GET /replies` (filters: needs_review, classification incl. `unclassified`, lead_id; paged), `PUT /replies/{id}/classification` (`{label, follow_up_date, referral, summary}`; 404 for another client's reply) |
| Reports | `GET /reports/interested` (interested leads with their latest interested reply; paged), `GET /reports/interested.csv` (BOM, formula guard, `X-Lead-Count`, audit `leads.exported`), `GET /dashboard/summary` (leads per status; this month's leads added, contacted, replies, newly interested; all-time reply rate; month-to-date spend per kind vs budget; review queue, replies to review, approved unsent per channel), `GET /dashboard/replies?weeks=N` (1–52, default 12: replies and interested replies per ISO week, UTC, oldest first, empty weeks as zero) |
| Users | `GET /users`, `POST /users/invite`, `PATCH /users/{id}` |
| Admin | Platform admin only, cross-tenant (`system_session`, no lead content): `GET /admin/clients` (per client: mode, budget, month spend, leads per status, integration statuses, pushes given up / retrying, webhook events failed in 30 days / pending, last webhook, replies to review / unclassified, and a `problems` list), `GET /admin/costs?month=YYYY-MM` (spend per client and kind; default this month, UTC) |
| Health (not under `/api/v1`) | `GET /health`, `GET /health/ready` (§12.1) |
| Webhooks | `POST /webhooks/heyreach/{client_id}?token=<secret>`, `POST /webhooks/instantly/{client_id}` (`X-Webhook-Secret` header); no JWT. 200 `{status: accepted \| duplicate}`, 401 wrong secret, 400 not a JSON object, 413 too large |
| Internal (not under `/api/v1`) | `POST /internal/auth/password`, `POST /internal/auth/google` (Next.js server only, `INTERNAL_API_KEY`; §11.1) |

The frontend uses a client generated from FastAPI's OpenAPI schema (`apps/web/lib/api/`). Regenerate it whenever API schemas change.

### 13.1 Frontend design

`DESIGN.md` is the source of truth for how the web app looks; this section records how it is wired.

- **Tokens** live once in `app/globals.css`: brand, neutral, feedback and lead-status colours as CSS variables, mapped to shadcn's variables and to Tailwind theme names (`bg-rocket-blue`, `text-subtle`, `text-h1`, `font-heading`, …). Components never hard-code hex values. Fonts (Inter, Poppins, Roboto Mono) load through `next/font` in `app/layout.tsx`.
- **Primitives** in `components/ui/` are shadcn/ui components restyled to the tokens (button variants incl. the one-per-page yellow `highlight` pill, 12px cards without shadow, mono-header tables, underline tabs, 40px inputs, right-side sheet).
- **Shared components** in `components/`: `Page`/`PageHeader` (section label, title, description, actions), `SectionLabel`, `StatCard` (one navy `highlight` per dashboard), `StatusBadge` + `ChannelBadge`, `IconTile`, `EmptyState`, `DataTable`/`NameCell`, `RepliesChart`, `LeadSheet`, `TopBar`, `Nav`. Pages compose these rather than restyling per page.
- **Shell:** navy sidebar (yellow Review count from `GET /review`), drawer below 1024px; white top bar with lead search (→ `/leads?q=`); content on the muted canvas, max width 1280.
- **Pipeline progress:** after an Apollo search or CSV upload, the Leads page follows that batch (`components/PipelineProgress.tsx`): polls `POST /leads/progress` every 3 s until every lead is ready or rejected, shows Checking → Researching → Writing & QA → Ready with live counts and per-lead tracks, refreshes the table as counts move, and keeps the batch in `localStorage` until dismissed.
- **Screens:** split-screen sign-in; onboarding step tiles; dashboard (highlight + stat cards, replies-over-time chart, pipeline bars, latest interested, waiting and spend); leads table with a side sheet (Overview · Research brief · Messages · Activity); two-panel review queue; replies with underline tabs.
- **Charts** follow DESIGN.md §6.8 colours, one axis, and always have a legend, a hover tooltip and a table view (sky is below 3:1 on white).
- Older form styles that are not yet on primitives (`.card`, `.form-grid`, `.issue-blocker`, …) are token-based classes in the `components` layer of `globals.css`, so Tailwind utilities override them.

---

## 14. Testing

| Level | What | Tools |
| --- | --- | --- |
| Unit | Status transitions, scoring, dedupe, QA deterministic checks, dedupe keys, URL normalisation | pytest |
| Agent | Prompt → schema parsing with recorded OpenAI responses; no live calls in CI | pytest + fixtures |
| Provider | Adapters against recorded HeyReach / Instantly payloads | pytest + `respx` |
| Integration | Full pipeline with real Postgres + Redis and fake providers (`test_end_to_end.py`: one lead from Apollo to the interested report); webhook → stop other channel; tenant isolation | pytest + Docker Compose |
| Pilot | The same run against a pilot client's test campaigns with live keys, by hand (`docs/DEVELOPMENT.md`, "Pilot run"), before the client goes live | live accounts |
| Frontend | Components and key flows | Vitest + Playwright |

Must-have test scenarios:

- A reply on LinkedIn stops the email sequence, and vice versa.
- An unsubscribe reply suppresses both channels even at low confidence; an interested reply alerts once.
- The same webhook delivered twice is processed once.
- A lead with no reply is closed only when every sent channel has finished and none is waiting.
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
MODEL_RESEARCH, MODEL_STRUCTURE, MODEL_WRITING, MODEL_QA   # no defaults: set all four (§7)
MODEL_CLASSIFIER, MODEL_ONBOARDING
KMS_KEY_ID (or ENCRYPTION_KEY for local dev only)
AUTH_JWKS_URL or AUTH_PUBLIC_KEY_PATH, AUTH_AUDIENCE, INTERNAL_API_KEY
S3_BUCKET, S3_ENDPOINT
SENTRY_DSN, SENTRY_TRACES_SAMPLE_RATE=0, LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY
EMAIL_STAGGER_DAYS=2
LI_INVITE_MAX_CHARS=280
RESEARCH_CACHE_TTL_DAYS=30                         # company notes cache (§8.2)
RESEARCH_SEARCH_CONTEXT=low                        # web_search context size: low | medium | high
PERSON_RESEARCH_MIN_SCORE=70                       # below: company research only (§8.2)
WRITER_MAX_OUTPUT_TOKENS=700, QA_MAX_OUTPUT_TOKENS=300   # include reasoning tokens
USE_OPENAI_BATCH=false                             # structure + write via the Batch API (§7)
MAX_COST_PER_LEAD_USD=0.05                         # log a warning when a lead passes it
RECONTACT_COOLDOWN_DAYS=90
CLASSIFIER_REVIEW_THRESHOLD=0.6
PUSH_BATCH_SIZE=100
LINKEDIN_SEQUENCE_DAYS=30, EMAIL_SEQUENCE_DAYS=21     # a sent channel is finished after this (§10.4)
BUDGET_WARNING_SHARE=0.8                           # early budget alert (§12)
WEB_APP_URL                                        # links in alerts
SMTP_HOST, SMTP_PORT=587, SMTP_USERNAME, SMTP_PASSWORD, SMTP_FROM, SMTP_STARTTLS=true   # alert email; empty host = off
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
- Build UI from `DESIGN.md` and the components in §13.1; add new colours, fonts, radii or shadows to `DESIGN.md` and `globals.css` first.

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
7. **Writing + QA agents** — variables schema, deterministic checks, LLM QA, sentence fixes, rewrite loop (at most 2), review queue API + UI.
8. **Orchestrator** — HeyReach and Instantly adapters, push task, stagger, retry job.
9. **Webhooks** — endpoints, dedupe, processing, cross-channel stop, bounce and unsubscribe handling.
10. **Classifier and reporting** — classifier agent, reply routing, alerts, interested report + CSV, dashboard summary.
11. **Hardening** — close-finished-sequences job, budgets and quotas, monitoring, end-to-end test with a pilot client's sandbox campaigns. Done except the live pilot run, which waits for HeyReach and Instantly keys and test campaigns (`docs/DEVELOPMENT.md`, "Pilot run").

---

## 18. Requirement traceability (MVP)

| SRS IDs | Location |
| --- | --- |
| ONB-01, ONB-03–07 | `api/onboarding.py`, `api/integrations.py`, `services/clients.py`, `apps/web/app/onboarding/` |
| ONB-02 | `agents/onboarding/` |
| SRC-01–03, SRC-05 | `providers/sources/`, `services/sourcing.py`, `tasks/sourcing.py`, `api/sourcing.py`, `apps/web/components/ApolloSearch.tsx` |
| VAL-01–05 | `services/validation.py`, `services/lead_intake.py`, `services/scoring.py`, `providers/verification/` |
| RES-01–05 | `agents/research/`, `models/company_research_cache.py` |
| WRT-01–05 | `agents/writing/` |
| QA-01–04 | `agents/qa/`, `api/review.py` |
| ORC-01–06 | `orchestrator/` (`close.py` for ORC-05), `services/sending.py`, `services/exports.py`, `tasks/push.py`, `tasks/scheduled.py`, `worker.py` (beat) |
| WHK-01–06 | `api/webhooks/`, `services/webhook_intake.py`, `services/webhook_processing.py`, `orchestrator/stop.py`, `providers/*/` (`parse_webhook`, `stop_lead`), `tasks/webhooks.py` |
| CLS-01–03 | `agents/classifier/`, `services/replies.py`, `services/reply_routing.py`, `services/alerts.py`, `providers/notify/`, `api/replies.py`, `tasks/classifier.py`, `apps/web/app/replies/` |
| RPT-01–03 | `api/reports.py`, `services/reports.py`, `apps/web/app/dashboard/`, `apps/web/app/replies/` (Interested tab) |
| ADM-01–03 | `api/admin.py`, `services/admin.py`, `services/costs.py`, `services/budget.py` |
| NFR-07, monitoring | `services/budget.py`, `core/monitoring.py`, `main.py` (`/health/ready`) |
| SEC-01–05 | `core/tenancy.py`, `core/crypto.py`, `core/audit.py`, `core/passwords.py`, `services/auth.py`, `api/internal_auth.py`, `apps/web/auth.ts`, `apps/web/app/api/backend/` |
| CMP-01–09 | `services/suppression.py`, `services/validation.py`, `agents/research/prompts.py`, provider push checks |
