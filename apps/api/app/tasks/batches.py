"""Batch API jobs (USE_OPENAI_BATCH, §7, §10.2): submit queued requests, apply results."""

from uuid import UUID

from app.services.llm_batches import collect, submit_pending
from app.tasks import run
from app.tasks.push import push_client
from app.tasks.writing import write_messages
from app.worker import celery_app


@celery_app.task(name="app.tasks.batches.submit_llm_batches")
def submit_llm_batches() -> int:
    return run(submit_pending())


@celery_app.task(name="app.tasks.batches.collect_llm_batches")
def collect_llm_batches() -> int:
    result = run(collect())
    pushed: set[UUID] = set()
    for kind, client_id, lead_id, outcome in result.follow_ups:
        if kind == "structure" and outcome == "researched":
            write_messages.delay(str(client_id), str(lead_id))
        elif kind == "write" and outcome == "approved" and client_id not in pushed:
            pushed.add(client_id)  # autopilot: send now if a tool is connected
            push_client.delay(str(client_id))
    return result.done
