"""Run the lead pipeline by hand (development, or when Celery is not running).

    .venv/Scripts/python scripts/pipeline.py connect-dev-keys --client "Dev Company"
    .venv/Scripts/python scripts/pipeline.py source --client "Dev Company" [--limit 10]
    .venv/Scripts/python scripts/pipeline.py validate --client "Dev Company"
    .venv/Scripts/python scripts/pipeline.py research --client "Dev Company" [--limit 3 | --lead ID]
    .venv/Scripts/python scripts/pipeline.py write --client "Dev Company" [--limit 3 | --lead ID]
    .venv/Scripts/python scripts/pipeline.py push --client "Dev Company" [--lead ID]
    .venv/Scripts/python scripts/pipeline.py export --client "Dev Company" --channel email
        [--mark-sent] [--out approved.csv]

``connect-dev-keys`` saves the DEV_*_API_KEY values from .env (Apollo, MillionVerifier,
HeyReach, Instantly; empty ones are skipped) as the client's integrations, each key
checked with the provider first. HeyReach / Instantly also need a campaign mapped
(Settings → Campaigns) before ``push`` sends anything.
``source`` spends Apollo credits: about one per new person. ``--limit`` sets the
run's size (ignoring the daily quota); without it the remaining daily quota applies.
New leads are then validated: one MillionVerifier credit per email still unverified.
``research`` writes briefs for `qualified` leads (OpenAI with web search, roughly
about $0.20 per lead; company notes are reused for 7 days). ``--limit`` defaults to 3.
``write`` writes and QA-checks messages for researched leads (about $0.05 per lead per round);
copilot leads then wait in the review queue. ``--lead`` runs a step for one lead.
``push`` sends approved leads to the connected tools (LinkedIn now, email after the
stagger); channels that are not set up are reported and skipped. ``export`` writes the
approved leads of one channel as CSV; ``--mark-sent`` records them as sent by hand so
they are never pushed later.
"""

import argparse
import asyncio
import sys
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.core.db import client_session, system_session  # noqa: E402
from app.core.errors import DomainError  # noqa: E402
from app.core.tenancy import TenantContext  # noqa: E402
from app.models import Client  # noqa: E402
from app.models.enums import Channel, IntegrationProvider  # noqa: E402
from app.orchestrator.push import push_client  # noqa: E402
from app.services import integrations  # noqa: E402
from app.services.exports import export_approved  # noqa: E402
from app.services.messages import leads_awaiting_messages, write_for_lead  # noqa: E402
from app.services.research import leads_awaiting_research, research_lead  # noqa: E402
from app.services.sourcing import run_sourcing  # noqa: E402
from app.services.validation import validate_leads  # noqa: E402


async def _client_id(name: str) -> UUID:
    async with system_session() as db:
        client_id = await db.scalar(select(Client.id).where(Client.name == name))
    if client_id is None:
        sys.exit(f"No client named {name!r}")
    return client_id


async def connect_dev_keys(name: str) -> None:
    settings = get_settings()
    client_id = await _client_id(name)
    keys = {
        IntegrationProvider.APOLLO: settings.dev_apollo_api_key,
        IntegrationProvider.VERIFIER: settings.dev_verifier_api_key,
        IntegrationProvider.HEYREACH: settings.dev_heyreach_api_key,
        IntegrationProvider.INSTANTLY: settings.dev_instantly_api_key,
    }
    for provider, key in keys.items():
        if not key:
            print(f"{provider.value}: DEV_{provider.value.upper()}_API_KEY is empty, skipped")
            continue
        async with client_session(client_id) as db:
            try:
                await integrations.save_integration(
                    db, TenantContext.system(client_id), provider, key
                )
            except DomainError as exc:
                print(f"{provider.value}: not saved: {exc}")
                continue
        print(f"{provider.value}: key checked and saved")


async def source(name: str, limit: int | None) -> None:
    client_id = await _client_id(name)
    run = await run_sourcing(client_id, limit=limit)
    if run.skipped:
        sys.exit(f"Nothing sourced: {run.skipped}")
    print(
        f"Requested {run.requested}: {run.created} new, {run.duplicates} duplicates, "
        f"{run.credits_used} Apollo credits"
    )
    if run.error:
        print(f"Stopped early: {run.error}")
    if run.created_ids:
        await _validate(client_id, run.created_ids)


async def _validate(client_id: UUID, lead_ids: list[UUID] | None = None) -> None:
    result = await validate_leads(client_id, lead_ids, limit=len(lead_ids) if lead_ids else None)
    print(
        f"Validated: {result.qualified} qualified, {result.rejected} rejected, "
        f"{result.deferred} waiting, {result.checks} email checks"
    )
    for note in result.notes:
        print(f"  note: {note}")


async def validate(name: str) -> None:
    await _validate(await _client_id(name))


async def research(name: str, limit: int, lead: UUID | None) -> None:
    client_id = await _client_id(name)
    lead_ids = [lead] if lead else await leads_awaiting_research(client_id, limit)
    if not lead_ids:
        sys.exit("No qualified leads waiting for research")
    for lead_id in lead_ids:
        result = await research_lead(client_id, lead_id)
        print(f"{lead_id}: {result.outcome}" + (f" ({result.reason})" if result.reason else ""))


async def write(name: str, limit: int, lead: UUID | None) -> None:
    client_id = await _client_id(name)
    lead_ids = [lead] if lead else await leads_awaiting_messages(client_id, limit)
    if not lead_ids:
        sys.exit("No researched leads waiting for messages")
    for lead_id in lead_ids:
        result = await write_for_lead(client_id, lead_id)
        detail = f" ({result.reason})" if result.reason else ""
        print(f"{lead_id}: {result.outcome}{detail}, {result.versions} version(s)")


async def push(name: str, lead: UUID | None) -> None:
    client_id = await _client_id(name)
    run = await push_client(client_id, lead_ids=[lead] if lead else None)
    print(f"Pushed: {run.pushed or 'none'}; failed: {run.failed or 'none'}")
    if run.suppressed:
        print(f"Suppressed before sending: {run.suppressed}")
    for channel, why in run.waiting.items():
        print(f"  {channel}: not sent automatically: {why}")


async def export(name: str, channel: Channel, mark_sent: bool) -> tuple[str, int]:
    client_id = await _client_id(name)
    async with client_session(client_id) as db:
        return await export_approved(
            db, TenantContext.system(client_id), channel, mark_as_sent=mark_sent
        )


BOM = "\ufeff"  # spreadsheets then read names as UTF-8


def write_export(text: str, count: int, out: str | None, mark_sent: bool) -> None:
    if not out:
        sys.stdout.write(text)
        return
    Path(out).write_text(BOM + text, encoding="utf-8")
    print(f"{count} lead(s) written to {out}" + (", marked as sent" if mark_sent else ""))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    commands = ("connect-dev-keys", "source", "validate", "research", "write", "push", "export")
    for command in commands:
        p = sub.add_parser(command)
        p.add_argument("--client", required=True, help="client name")
        if command == "source":
            p.add_argument("--limit", type=int, help="most new leads to pull this run")
        if command in ("research", "write"):
            p.add_argument("--limit", type=int, default=3, help="most leads to process")
            p.add_argument("--lead", type=UUID, help="process this one lead only")
        if command == "push":
            p.add_argument("--lead", type=UUID, help="push this one lead only")
        if command == "export":
            p.add_argument("--channel", type=Channel, required=True, choices=list(Channel))
            p.add_argument("--mark-sent", action="store_true", help="record as sent by hand")
            p.add_argument("--out", help="file to write (default: stdout)")
    args = parser.parse_args()
    if args.command == "connect-dev-keys":
        asyncio.run(connect_dev_keys(args.client))
    elif args.command == "source":
        asyncio.run(source(args.client, args.limit))
    elif args.command == "research":
        asyncio.run(research(args.client, args.limit, args.lead))
    elif args.command == "write":
        asyncio.run(write(args.client, args.limit, args.lead))
    elif args.command == "push":
        asyncio.run(push(args.client, args.lead))
    elif args.command == "export":
        text, count = asyncio.run(export(args.client, args.channel, args.mark_sent))
        write_export(text, count, args.out, args.mark_sent)
    else:
        asyncio.run(validate(args.client))


if __name__ == "__main__":
    main()
