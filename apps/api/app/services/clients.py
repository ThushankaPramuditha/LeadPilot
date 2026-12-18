"""Client profile, mode and setup status (ONB-01, ONB-03-07)."""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm.catalog import MODEL_IDS, MODEL_OPTIONS, STEP_INFO, STEPS
from app.agents.llm.costs import WEB_SEARCH_USD_PER_CALL, price_for
from app.config import get_settings
from app.core import audit
from app.core.errors import NotFound, PermissionDenied, Unprocessable
from app.core.tenancy import TenantContext
from app.models.campaign_mapping import CampaignMapping
from app.models.client import Client
from app.models.enums import Channel, ClientMode, IntegrationProvider, SenderStatus, UserRole
from app.models.sender_account import SenderAccount
from app.schemas.ai_models import AIModelsOut, AIModelsUpdate, ModelOptionOut, StepModelOut
from app.schemas.client import ClientProfileUpdate, IcpProfile, SetupStatus
from app.services import credentials


async def get_client(db: AsyncSession, ctx: TenantContext) -> Client:
    client = await db.scalar(select(Client).where(Client.id == ctx.client_id))
    if client is None:
        raise NotFound("Client not found")
    return client


def is_profile_complete(client: Client) -> bool:
    """Enough for research and writing: an offer and some description of who to target."""
    icp = IcpProfile.model_validate(client.icp or {})
    return bool((client.offer or "").strip()) and bool(
        icp.description.strip() or icp.titles or icp.industries
    )


async def update_profile(db: AsyncSession, ctx: TenantContext, body: ClientProfileUpdate) -> Client:
    client = await get_client(db, ctx)
    before = _snapshot(client)
    client.name = body.name.strip()
    client.offer = body.offer.strip() or None
    icp = body.icp.model_copy(
        update={
            field: _clean_list(getattr(body.icp, field))
            for field in ("pain_points", "titles", "seniorities", "industries", "locations")
        }
    )
    client.icp = icp.model_dump(mode="json")
    client.brand_voice = body.brand_voice.strip() or None
    client.banned_phrases = _clean_list(body.banned_phrases)
    client.score_threshold = body.score_threshold
    if client.plan_id is None:  # on a plan, the plan sets quota and budget
        client.monthly_budget_usd = body.monthly_budget_usd
        client.daily_lead_quota = body.daily_lead_quota
    after = _snapshot(client)
    changed = sorted(k for k in after if after[k] != before[k])
    if changed:
        audit.record(
            db,
            ctx,
            "client.profile_updated",
            target_type="client",
            target_id=client.id,
            details={"fields": changed},
        )
    await db.commit()
    return client


def _snapshot(client: Client) -> dict[str, object]:
    return {
        "name": client.name,
        "offer": client.offer,
        "icp": client.icp,
        "brand_voice": client.brand_voice,
        "banned_phrases": client.banned_phrases,
        "score_threshold": client.score_threshold,
        "monthly_budget_usd": client.monthly_budget_usd,
        "daily_lead_quota": client.daily_lead_quota,
    }


async def set_mode(db: AsyncSession, ctx: TenantContext, mode: ClientMode) -> Client:
    client = await get_client(db, ctx)
    if mode == ClientMode.AUTOPILOT and not is_profile_complete(client):
        # Autopilot sends without human approval, so writing needs a real profile.
        raise Unprocessable("Complete the profile (offer and ideal customer) before autopilot")
    if client.mode != mode:
        audit.record(
            db,
            ctx,
            "client.mode_changed",
            target_type="client",
            target_id=client.id,
            details={"from": client.mode.value, "to": mode.value},
        )
    client.mode = mode
    await db.commit()
    return client


async def start_blockers(db: AsyncSession, ctx: TenantContext, client: Client) -> list[str]:
    """What must be done before LeadPilot can start finding leads (empty: ready)."""
    blockers = []
    if client.plan_id is None:
        blockers.append("choose a plan")
    if not is_profile_complete(client):
        blockers.append("complete the company profile (offer and ideal customer)")
    if client.daily_lead_quota <= 0:
        blockers.append("set the new leads per day")
    if await credentials.resolve_active(db, ctx.client_id, IntegrationProvider.APOLLO) is None:
        blockers.append("wait for LeadPilot to finish setting up lead search")
    return blockers


async def start(db: AsyncSession, ctx: TenantContext) -> Client:
    """Start LeadPilot for this client: sourcing runs now (queued by the caller), then
    every day. Sending waits until a channel is ready."""
    client = await get_client(db, ctx)
    blockers = await start_blockers(db, ctx, client)
    if blockers:
        raise Unprocessable("Before starting, " + "; ".join(blockers))
    if client.started_at is None:
        client.started_at = datetime.now(UTC)
        audit.record(db, ctx, "client.started", target_type="client", target_id=client.id)
        await db.commit()
    return client


async def pause(db: AsyncSession, ctx: TenantContext) -> Client:
    """Stop finding new leads. Leads already in progress carry on."""
    client = await get_client(db, ctx)
    if client.started_at is not None:
        client.started_at = None
        audit.record(db, ctx, "client.paused", target_type="client", target_id=client.id)
        await db.commit()
    return client


async def setup_status(db: AsyncSession, ctx: TenantContext, client: Client) -> SetupStatus:
    # The key each provider runs on for this client: its own, or the platform's.
    keys = await credentials.resolve_all(db, ctx.client_id, IntegrationProvider)
    channels = set(
        (
            await db.scalars(
                select(CampaignMapping.channel).where(CampaignMapping.client_id == ctx.client_id)
            )
        ).all()
    )
    connected = dict(
        (
            await db.execute(
                select(SenderAccount.channel, func.count())
                .where(
                    SenderAccount.client_id == ctx.client_id,
                    SenderAccount.status == SenderStatus.CONNECTED,
                )
                .group_by(SenderAccount.channel)
            )
        ).all()
    )
    return SetupStatus(
        connected_linkedin=connected.get(Channel.LINKEDIN, 0),
        connected_inboxes=connected.get(Channel.EMAIL, 0),
        start_blockers=await start_blockers(db, ctx, client),
        profile_complete=is_profile_complete(client),
        integrations={provider: key.status for provider, key in keys.items()},
        linkedin_mapped=Channel.LINKEDIN in channels,
        email_mapped=Channel.EMAIL in channels,
    )


def _clean_list(items: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    for item in items:
        text = item.strip()
        if text and text.casefold() not in seen:
            seen[text.casefold()] = text
    return list(seen.values())


# ---------------------------------------------------------------- AI models (§7)


def ai_models_overview(client: Client) -> AIModelsOut:
    """Each step's choice, the .env default, and the prices for a cost estimate."""
    settings = get_settings()
    chosen = client.ai_models or {}
    defaults = {s: getattr(settings, f"model_{s}").strip() or None for s in STEPS}
    steps = [
        StepModelOut(
            step=s,
            label=STEP_INFO[s].label,
            description=STEP_INFO[s].description,
            chosen=chosen.get(s),
            default=defaults[s],
            recommended=STEP_INFO[s].recommended,
            input_tokens=STEP_INFO[s].input_tokens,
            output_tokens=STEP_INFO[s].output_tokens,
            web_searches=STEP_INFO[s].web_searches,
        )
        for s in STEPS
    ]
    options = [(m.id, m.label, m.note, True) for m in MODEL_OPTIONS]
    extra = sorted({m for m in [*defaults.values(), *chosen.values()] if m and m not in MODEL_IDS})
    options += [(m, m, "Set in .env; not offered in the list.", False) for m in extra]
    models = []
    for model_id, label, note, selectable in options:
        price = price_for(model_id)
        models.append(
            ModelOptionOut(
                id=model_id,
                label=label,
                note=note,
                input_usd_per_million=price.input if price else None,
                cached_input_usd_per_million=price.cached_input if price else None,
                output_usd_per_million=price.output if price else None,
                selectable=selectable,
            )
        )
    return AIModelsOut(
        steps=steps,
        models=models,
        web_search_usd=WEB_SEARCH_USD_PER_CALL,
        set_by_plan=client.plan_id is not None,
    )


async def set_ai_models(db: AsyncSession, ctx: TenantContext, body: AIModelsUpdate) -> Client:
    client = await get_client(db, ctx)
    if client.plan_id is not None and ctx.role != UserRole.PLATFORM_ADMIN:
        raise PermissionDenied("The AI models are set by your plan")
    wanted = {s: m.strip() for s, m in body.model_dump().items() if m and m.strip()}
    unknown = sorted({m for m in wanted.values() if m not in MODEL_IDS})
    if unknown:
        raise Unprocessable(
            "Unknown model: "
            + ", ".join(unknown)
            + ". Choose one of "
            + ", ".join(sorted(MODEL_IDS))
        )
    if wanted != (client.ai_models or {}):
        audit.record(
            db,
            ctx,
            "client.ai_models_changed",
            target_type="client",
            target_id=client.id,
            details={"from": client.ai_models or {}, "to": wanted},
        )
    client.ai_models = wanted
    await db.commit()
    return client
