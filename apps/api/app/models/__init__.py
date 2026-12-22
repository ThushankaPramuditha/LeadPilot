"""SQLAlchemy models, one file per entity (§6). Import every model here so Alembic sees it."""

from app.models.audit_log import AuditLog
from app.models.base import Base
from app.models.campaign_mapping import CampaignMapping
from app.models.client import Client
from app.models.company_research_cache import CompanyResearchCache
from app.models.competitor import Competitor, CompetitorPost
from app.models.cost_record import CostRecord
from app.models.integration import Integration
from app.models.lead import Lead
from app.models.lead_status_history import LeadStatusHistory
from app.models.llm_batch_job import LLMBatchJob
from app.models.message_set import MessageSet
from app.models.plan import Plan
from app.models.platform_credential import PlatformCredential
from app.models.reply import Reply
from app.models.research_brief import ResearchBriefRecord
from app.models.sales_nav_order import SalesNavOrder
from app.models.source_cursor import SourceCursor
from app.models.suppression import Suppression
from app.models.user import User
from app.models.webhook_event import WebhookEvent

__all__ = [
    "AuditLog",
    "Base",
    "CampaignMapping",
    "Client",
    "CompanyResearchCache",
    "CostRecord",
    "Integration",
    "Lead",
    "LLMBatchJob",
    "LeadStatusHistory",
    "MessageSet",
    "Plan",
    "PlatformCredential",
    "Reply",
    "ResearchBriefRecord",
    "SalesNavOrder",
    "Competitor",
    "CompetitorPost",
    "SourceCursor",
    "Suppression",
    "User",
    "WebhookEvent",
]
