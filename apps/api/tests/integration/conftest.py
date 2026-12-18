"""Integration fixtures: real PostgreSQL, migrated schema, fake auth.

Uses ``TEST_DATABASE_URL`` (default: the ``leadpilot_test`` database next to the dev
one). The schema is rebuilt from migrations once per run and all tables are
truncated before each test. Tests are skipped if the database is unreachable.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import get_settings
from app.core import db as core_db
from app.core.auth import get_token_verifier
from app.models import Client, User
from app.models.enums import IntegrationProvider, UserRole
from tests.fakes.heyreach import FakeHeyReach
from tests.fakes.instantly import FakeInstantly
from tests.fakes.lead_source import FakeApollo
from tests.fakes.providers import FakeProviderState
from tests.fakes.verifier import FakeVerifier
from tests.jwt_helpers import make_token, test_verifier

API_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_TEST_URL = "postgresql+asyncpg://leadpilot:leadpilot@localhost:5432/leadpilot_test"


async def _reachable(url: str) -> str | None:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return None
    except Exception as exc:  # noqa: BLE001 - any failure means "skip"
        return f"{type(exc).__name__}: {exc}"
    finally:
        await engine.dispose()


def _alembic_config(url: str) -> Config:
    cfg = Config(os.path.join(API_ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(API_ROOT, "alembic"))
    cfg.attributes["database_url"] = url
    return cfg


@pytest.fixture(scope="session")
async def database_url() -> AsyncIterator[str]:
    url = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL)
    if error := await _reachable(url):
        pytest.skip(f"Test database unavailable ({error}). Set TEST_DATABASE_URL.")

    os.environ["DATABASE_URL"] = url
    get_settings.cache_clear()
    core_db.get_engine.cache_clear()
    core_db.get_sessionmaker.cache_clear()

    # Alembic's env.py runs its own event loop, so run it off this one.
    cfg = _alembic_config(url)
    await asyncio.to_thread(command.downgrade, cfg, "base")
    await asyncio.to_thread(command.upgrade, cfg, "head")
    yield url
    await core_db.get_engine().dispose()


@pytest.fixture(autouse=True)
async def clean_db(database_url: str) -> None:
    async with core_db.system_session() as session:
        await session.execute(
            text("TRUNCATE clients, company_research_cache, platform_credentials, plans CASCADE")
        )
        await session.commit()


@pytest.fixture
async def api(database_url: str) -> AsyncIterator[AsyncClient]:
    from app.main import app

    app.dependency_overrides[get_token_verifier] = test_verifier
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


@dataclass
class SeededTenant:
    client: Client
    admin: User
    member: User

    @property
    def admin_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {make_token(str(self.admin.id))}"}

    @property
    def member_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {make_token(str(self.member.id))}"}


async def seed_tenant(name: str, admin_role: UserRole = UserRole.CLIENT_ADMIN) -> SeededTenant:
    slug = name.lower().replace(" ", "-")
    async with core_db.system_session() as session:
        # Started, like every client that existed before Start was added.
        client = Client(name=name, started_at=datetime.now(UTC))
        session.add(client)
        await session.flush()
        admin = User(
            client_id=client.id,
            email=f"admin@{slug}.test",
            role=admin_role,
            auth_provider_id=f"auth|{slug}-admin",
        )
        member = User(
            client_id=client.id,
            email=f"member@{slug}.test",
            role=UserRole.CLIENT_USER,
            auth_provider_id=f"auth|{slug}-member",
        )
        session.add_all([admin, member])
        await session.commit()
        return SeededTenant(client=client, admin=admin, member=member)


@pytest.fixture
async def tenant_a() -> SeededTenant:
    return await seed_tenant("Acme")


@pytest.fixture
async def tenant_b() -> SeededTenant:
    return await seed_tenant("Globex")


async def get_platform() -> SeededTenant:
    """The platform's own workspace, whose admin is a platform admin (superadmin);
    created on first use in a test."""
    async with core_db.system_session() as session:
        admin = await session.scalar(select(User).where(User.role == UserRole.PLATFORM_ADMIN))
        if admin is not None:
            client = await session.get(Client, admin.client_id)
            member = await session.scalar(
                select(User).where(User.client_id == admin.client_id, User.id != admin.id)
            )
            assert client is not None and member is not None
            return SeededTenant(client=client, admin=admin, member=member)
    return await seed_tenant("LeadPilot HQ", admin_role=UserRole.PLATFORM_ADMIN)


@pytest.fixture
async def platform() -> SeededTenant:
    return await get_platform()


async def save_platform_key(
    api: AsyncClient, platform: SeededTenant, provider: str, key: str
) -> dict[str, Any]:
    resp = await api.put(
        f"/api/v1/admin/platform-keys/{provider}",
        json={"api_key": key},
        headers=platform.admin_headers,
    )
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


@dataclass
class FakeProviders:
    heyreach: FakeProviderState
    instantly: FakeProviderState
    apollo: FakeProviderState
    verifier: FakeProviderState


@pytest.fixture
def providers(monkeypatch: pytest.MonkeyPatch) -> FakeProviders:
    """Replace real adapters with fakes.

    Valid keys: hr-good-key, in-good-key, ap-good-key, mv-good-key."""
    from app.providers import factory

    fakes = FakeProviders(
        heyreach=FakeProviderState("heyreach", valid_keys={"hr-good-key"}),
        instantly=FakeProviderState("instantly", valid_keys={"in-good-key"}),
        apollo=FakeProviderState("apollo", valid_keys={"ap-good-key"}),
        verifier=FakeProviderState("verifier", valid_keys={"mv-good-key"}),
    )
    monkeypatch.setitem(
        factory.BUILDERS, IntegrationProvider.HEYREACH, lambda k: FakeHeyReach(k, fakes.heyreach)
    )
    monkeypatch.setitem(
        factory.BUILDERS,
        IntegrationProvider.INSTANTLY,
        lambda k: FakeInstantly(k, fakes.instantly),
    )
    monkeypatch.setitem(
        factory.BUILDERS, IntegrationProvider.APOLLO, lambda k: FakeApollo(k, fakes.apollo)
    )
    monkeypatch.setitem(
        factory.BUILDERS,
        IntegrationProvider.VERIFIER,
        lambda k: FakeVerifier(k, fakes.verifier),
    )
    return fakes


# ---------------------------------------------------------------- alerts, webhook queue


class FakeMailer:
    """Stands in for ``SmtpMailer``; ``sent`` keeps (to, subject, body)."""

    def __init__(self, *, configured: bool = True, error: Exception | None = None) -> None:
        self._configured = configured
        self.error = error
        self.sent: list[tuple[list[str], str, str]] = []

    def configured(self) -> bool:
        return self._configured

    async def send(self, to: list[str], subject: str, body: str) -> None:
        if self.error:
            raise self.error
        self.sent.append((to, subject, body))


class FakeSlack:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.error: Exception | None = None

    async def send(self, text: str) -> None:
        if self.error:
            raise self.error
        self.sent.append(text)


@pytest.fixture
def mailer(monkeypatch: pytest.MonkeyPatch) -> FakeMailer:
    fake = FakeMailer()
    monkeypatch.setattr("app.services.alerts.SmtpMailer", lambda: fake)
    monkeypatch.setattr("app.services.budget.SmtpMailer", lambda: fake)
    return fake


@pytest.fixture
def slack(monkeypatch: pytest.MonkeyPatch) -> FakeSlack:
    from app.providers import factory

    fake = FakeSlack()
    monkeypatch.setitem(factory.BUILDERS, IntegrationProvider.SLACK, lambda url: fake)
    return fake


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[UUID, UUID]]:
    """Webhook events the endpoint would queue; tests process them directly."""
    calls: list[tuple[UUID, UUID]] = []
    monkeypatch.setattr("app.api.webhooks.common.enqueue", lambda c, e: calls.append((c, e)))
    return calls
