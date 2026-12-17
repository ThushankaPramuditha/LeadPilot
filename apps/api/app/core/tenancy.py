"""TenantContext(client_id, user_id, role) resolved from the JWT (§11, SEC-01)."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class TenantContext:
    client_id: UUID
    user_id: UUID
    role: str  # platform_admin | client_admin | client_user
