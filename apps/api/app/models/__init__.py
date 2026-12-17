"""SQLAlchemy models, one file per entity (§6). Import every model here so Alembic sees it."""

from app.models.base import Base
from app.models.client import Client
from app.models.cost_record import CostRecord
from app.models.integration import Integration
from app.models.lead import Lead
from app.models.lead_status_history import LeadStatusHistory
from app.models.suppression import Suppression
from app.models.user import User

__all__ = [
    "Base",
    "Client",
    "CostRecord",
    "Integration",
    "Lead",
    "LeadStatusHistory",
    "Suppression",
    "User",
]
