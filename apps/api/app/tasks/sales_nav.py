"""Sales Navigator lists: import finished orders, then check the new leads."""

from app.services.sales_nav import poll_orders
from app.services.validation import validate_leads
from app.tasks import run
from app.tasks.research import research_lead
from app.worker import celery_app


@celery_app.task(name="app.tasks.sales_nav.poll_sales_nav_orders")
def poll_sales_nav_orders() -> dict[str, int]:
    async def go() -> dict[str, int]:
        result = await poll_orders()
        qualified = 0
        for client_id, lead_ids in result.created.items():
            validated = await validate_leads(client_id, lead_ids, limit=len(lead_ids))
            for lead_id in validated.qualified_ids:
                research_lead.delay(str(client_id), str(lead_id))
            qualified += validated.qualified
        return {
            "checked": result.checked,
            "imported": result.imported,
            "qualified": qualified,
            "errors": result.errors,
        }

    return run(go())
