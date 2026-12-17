# LeadPilot

AI lead generation platform. See [ARCHITECTURE.md](ARCHITECTURE.md) for the technical source of truth.

## Layout

- `apps/api` — Python 3.12 / FastAPI backend, Celery workers, agents, provider adapters
- `apps/web` — Next.js (App Router) frontend

## Getting started

```bash
cp .env.example .env    # fill in values; never commit .env
make dev                # postgres, redis, api, worker, beat, web
make migrate
make check              # lint + typecheck + tests
```
