# LeadPilot

AI lead generation platform. See [ARCHITECTURE.md](ARCHITECTURE.md) for the technical source of truth.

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
