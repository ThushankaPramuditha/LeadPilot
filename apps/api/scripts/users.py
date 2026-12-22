"""Manage sign-in accounts from the command line (no self sign-up in the MVP).

    .venv/Scripts/python scripts/users.py add EMAIL --client "Dev Company" [--role R] [--force]
    .venv/Scripts/python scripts/users.py set-password EMAIL [--generate]
    .venv/Scripts/python scripts/users.py set-email OLD_EMAIL NEW_EMAIL
    .venv/Scripts/python scripts/users.py set-role EMAIL ROLE

``add`` creates the client if it does not exist, and refuses a user over the seats of
the client's plan unless ``--force``. The person can then sign in with
Google (if EMAIL is their Google address) or with a password set here.
``set-password`` reads the new password from the prompt, or with ``--generate``
creates a random one and prints it once. ``set-email`` changes the sign-in address
and unlinks Google (it was linked to the old address; the Google account for the new
address links on its first sign-in). The password, role and client stay.
``set-role`` changes a role, e.g. ``platform_admin`` for the LeadPilot staff who set
the platform keys and each client's sending (the Admin page). It takes effect on the
person's next request.
"""

import argparse
import asyncio
import getpass
import secrets
import sys
from pathlib import Path

from sqlalchemy import func, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import audit  # noqa: E402
from app.core.db import system_session  # noqa: E402
from app.core.passwords import hash_password, validate_new  # noqa: E402
from app.core.tenancy import TenantContext  # noqa: E402
from app.models import Client, User  # noqa: E402
from app.models.enums import UserRole  # noqa: E402
from app.services.plans import seats_left  # noqa: E402
from app.services.urls import normalize_email  # noqa: E402


async def add(email: str, client_name: str, role: UserRole, force: bool = False) -> None:
    email = normalize_email(email) or ""
    async with system_session() as db:
        if await db.scalar(select(User).where(func.lower(User.email) == email)):
            sys.exit(f"{email} already has an account")
        client = await db.scalar(select(Client).where(Client.name == client_name))
        if client is None:
            client = Client(name=client_name)
            db.add(client)
            await db.flush()
            print(f"Created client {client_name!r}")
        left = await seats_left(db, client.id)
        if left is not None and left <= 0 and not force:
            sys.exit(
                f"{client_name!r} has used all the seats of its plan (use --force to add anyway)"
            )
        db.add(User(client_id=client.id, email=email, role=role))
        await db.commit()
    print(f"Added {email} as {role.value} of {client_name!r}")


async def set_password(email: str, generate: bool) -> None:
    if generate:
        password = secrets.token_urlsafe(15)
    else:
        password = getpass.getpass("New password: ")
        if password != getpass.getpass("Repeat: "):
            sys.exit("Passwords differ")
    try:
        validate_new(password)
    except ValueError as exc:
        sys.exit(str(exc))
    async with system_session() as db:
        user = await db.scalar(select(User).where(func.lower(User.email) == email.lower()))
        if user is None:
            sys.exit(f"No account for {email}")
        user.password_hash = hash_password(password)
        user.failed_logins = 0
        user.locked_until = None
        await db.commit()
    print(f"Password set for {email}" + (f": {password}" if generate else ""))


async def set_email(old: str, new: str) -> None:
    new_email = normalize_email(new)
    if not new_email or "@" not in new_email:
        sys.exit(f"{new!r} is not an email address")
    async with system_session() as db:
        user = await db.scalar(select(User).where(func.lower(User.email) == old.lower()))
        if user is None:
            sys.exit(f"No account for {old}")
        taken = await db.scalar(select(User.id).where(func.lower(User.email) == new_email))
        if taken is not None and taken != user.id:
            sys.exit(f"{new_email} already has an account")
        user.email = new_email
        unlinked = user.auth_provider_id is not None
        user.auth_provider_id = None
        audit.record(
            db,
            TenantContext.system(user.client_id),
            "user.email_changed",
            target_type="user",
            target_id=user.id,
            details={"from": old.lower(), "to": new_email, "google_unlinked": unlinked},
        )
        await db.commit()
    note = " Google sign-in will link to the new address on first use." if unlinked else ""
    print(f"Email changed: {old} -> {new_email}.{note}")


async def set_role(email: str, role: UserRole) -> None:
    async with system_session() as db:
        user = await db.scalar(select(User).where(func.lower(User.email) == email.lower()))
        if user is None:
            sys.exit(f"No account for {email}")
        before = user.role
        user.role = role
        audit.record(
            db,
            TenantContext.system(user.client_id),
            "user.role_changed",
            target_type="user",
            target_id=user.id,
            details={"from": before.value, "to": role.value, "via": "scripts/users.py"},
        )
        await db.commit()
    print(f"{email}: {before.value} -> {role.value}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_add = sub.add_parser("add")
    p_add.add_argument("email")
    p_add.add_argument("--client", required=True)
    p_add.add_argument("--role", default="client_admin", choices=[r.value for r in UserRole])
    p_add.add_argument("--force", action="store_true", help="add even over the plan's seats")
    p_pw = sub.add_parser("set-password")
    p_pw.add_argument("email")
    p_pw.add_argument("--generate", action="store_true")
    p_email = sub.add_parser("set-email")
    p_email.add_argument("old_email")
    p_email.add_argument("new_email")
    p_role = sub.add_parser("set-role")
    p_role.add_argument("email")
    p_role.add_argument("role", choices=[r.value for r in UserRole])
    args = parser.parse_args()
    if args.cmd == "add":
        asyncio.run(add(args.email, args.client, UserRole(args.role), args.force))
    elif args.cmd == "set-email":
        asyncio.run(set_email(args.old_email, args.new_email))
    elif args.cmd == "set-role":
        asyncio.run(set_role(args.email, UserRole(args.role)))
    else:
        asyncio.run(set_password(args.email, args.generate))


if __name__ == "__main__":
    main()
