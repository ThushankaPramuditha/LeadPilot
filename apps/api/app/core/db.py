"""Async SQLAlchemy engine and session factories (ARCHITECTURE.md §11).

Two layers of tenant isolation:

1. Every query filters by ``client_id`` explicitly (services do this).
2. PostgreSQL row-level security. Each transaction sets ``app.client_id`` (and
   ``app.rls_bypass`` for system work) from ``session.info``, so the setting
   survives commits inside one session. A session with neither set sees no
   tenant rows at all (fail closed).

Use ``tenant_session(ctx)`` for request work and ``system_session()`` only for
platform-level work that legitimately spans tenants (auth lookup, admin, beat jobs).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session, SessionTransaction

from app.config import get_settings

if TYPE_CHECKING:
    from app.core.tenancy import TenantContext

_CLIENT_ID = "client_id"
_BYPASS = "rls_bypass"


class TenantAwareSession(Session):
    """Sync session class whose transactions carry the RLS settings."""


@event.listens_for(TenantAwareSession, "after_begin")
def _apply_rls_settings(
    session: Session, transaction: SessionTransaction, connection: Connection
) -> None:
    client_id: UUID | None = session.info.get(_CLIENT_ID)
    bypass: bool = session.info.get(_BYPASS, False)
    connection.execute(
        text(
            "SELECT set_config('app.client_id', :client_id, true), "
            "set_config('app.rls_bypass', :bypass, true)"
        ),
        {"client_id": str(client_id) if client_id else "", "bypass": "on" if bypass else "off"},
    )


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(get_settings().database_url, pool_pre_ping=True)


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        get_engine(), expire_on_commit=False, sync_session_class=TenantAwareSession
    )


def _new_session(**info: Any) -> AsyncSession:
    session = get_sessionmaker()()
    session.info.update(info)
    return session


@asynccontextmanager
async def tenant_session(ctx: "TenantContext") -> AsyncIterator[AsyncSession]:
    """Session restricted by RLS to ``ctx.client_id``."""
    async with _new_session(**{_CLIENT_ID: ctx.client_id}) as session:
        yield session


@asynccontextmanager
async def client_session(client_id: UUID) -> AsyncIterator[AsyncSession]:
    """Session restricted by RLS to one client, for background work with no signed-in user."""
    async with _new_session(**{_CLIENT_ID: client_id}) as session:
        yield session


@asynccontextmanager
async def system_session() -> AsyncIterator[AsyncSession]:
    """Session that bypasses RLS. Callers must still scope queries deliberately."""
    async with _new_session(**{_BYPASS: True}) as session:
        yield session
