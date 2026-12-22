"""Per-domain company research cache, RESEARCH_CACHE_TTL_DAYS (default 30) (RES-03).

Company notes are public-web research about a company, not about a client or a lead,
so they are shared by all clients. Agents never touch the database: the agent takes a
``CompanyCache`` and the caller passes the DB-backed one (``services.research``).
"""

from dataclasses import dataclass, field
from typing import Protocol

from app.agents.llm import Source


@dataclass(frozen=True)
class CompanyNotes:
    notes: str
    sources: list[Source]


class CompanyCache(Protocol):
    async def get(self, domain: str) -> CompanyNotes | None: ...

    async def put(self, domain: str, notes: CompanyNotes) -> None: ...


@dataclass
class MemoryCompanyCache:
    """For tests and one-off runs."""

    items: dict[str, CompanyNotes] = field(default_factory=dict)

    async def get(self, domain: str) -> CompanyNotes | None:
        return self.items.get(domain)

    async def put(self, domain: str, notes: CompanyNotes) -> None:
        self.items[domain] = notes
