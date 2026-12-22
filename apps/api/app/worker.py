"""Celery app + beat schedule (ARCHITECTURE.md §10.4)."""

from celery import Celery

from app.config import get_settings
from app.core.logging import configure_logging
from app.core.monitoring import init_sentry

configure_logging()
init_sentry("worker")

settings = get_settings()

celery_app = Celery("leadpilot", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
)
# Task modules, imported when a worker or beat starts. Listed explicitly:
# autodiscover_tasks(["app.tasks"]) only looks for an `app.tasks.tasks` module.
celery_app.conf.include = [
    "app.tasks.batches",
    "app.tasks.classifier",
    "app.tasks.competitors",
    "app.tasks.push",
    "app.tasks.research",
    "app.tasks.sales_nav",
    "app.tasks.scheduled",
    "app.tasks.sourcing",
    "app.tasks.validation",
    "app.tasks.visitors",
    "app.tasks.webhooks",
    "app.tasks.writing",
]

celery_app.conf.beat_schedule = {
    "run_sourcing": {"task": "app.tasks.scheduled.run_sourcing", "schedule": 24 * 3600},
    "validate_new_leads": {"task": "app.tasks.scheduled.validate_new_leads", "schedule": 10 * 60},
    "research_qualified_leads": {
        "task": "app.tasks.scheduled.research_qualified_leads",
        "schedule": 15 * 60,
    },
    # First pushes, staggered email and retries with backoff (ORC-02–06).
    "push_due_leads": {"task": "app.tasks.scheduled.push_due_leads", "schedule": 5 * 60},
    # Sales Navigator lists: import the finished ones (a quick no-op when none is open).
    "poll_sales_nav_orders": {
        "task": "app.tasks.sales_nav.poll_sales_nav_orders",
        "schedule": 5 * 60,
    },
    # Competitor engagement: daily, but each client acts only when due (competitors
    # monthly or on profile edits, their posts weekly).
    "run_competitor_engagement": {
        "task": "app.tasks.competitors.run_competitor_engagement",
        "schedule": 24 * 3600,
    },
    "close_finished_sequences": {
        "task": "app.tasks.scheduled.close_finished_sequences",
        "schedule": 3600,
    },
    "process_stale_webhook_events": {
        "task": "app.tasks.scheduled.process_stale_webhook_events",
        "schedule": 5 * 60,
    },
    "classify_pending_replies": {
        "task": "app.tasks.scheduled.classify_pending_replies",
        "schedule": 10 * 60,
    },
    # OpenAI Batch API (USE_OPENAI_BATCH): send queued requests, apply finished ones.
    # With batching off there is nothing queued and both are a quick no-op.
    "submit_llm_batches": {"task": "app.tasks.batches.submit_llm_batches", "schedule": 10 * 60},
    "collect_llm_batches": {
        "task": "app.tasks.batches.collect_llm_batches",
        "schedule": 10 * 60,
    },
    # Alerts at 80% / 100% of the monthly budget (NFR-07).
    "check_budgets": {"task": "app.tasks.scheduled.check_budgets", "schedule": 3600},
}

app = celery_app  # `celery -A app.worker` looks for `app` / `celery`
