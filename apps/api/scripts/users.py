"""Manage sign-in accounts from the command line (no self sign-up in the MVP).

    .venv/Scripts/python scripts/users.py add EMAIL --client "Dev Company" [--role client_admin]
    .venv/Scripts/python scripts/users.py set-password EMAIL [--generate]

``add`` creates the client if it does not exist. The person can then sign in with
Google (if EMAIL is their Google address) or with a password set here.
``set-password`` reads the new password from the prompt, or with ``--generate``
creates a random one and prints it once.
"""

import argparse
import asyncio
import getpass
import secrets
import sys
from pathlib import Path

from sqlalchemy import func, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.db import system_session  # noqa: E402
from app.core.passwords import hash_password, validate_new  # noqa: E402
from app.models import Client, User  # noqa: E402
from app.models.enums import UserRole  # noqa: E402
from app.services.urls import normalize_email  # noqa: E402


async def add(email: str, client_name: str, role: UserRole) -> None:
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_add = sub.add_parser("add")
    p_add.add_argument("email")
    p_add.add_argument("--client", required=True)
    p_add.add_argument("--role", default="client_admin", choices=[r.value for r in UserRole])
    p_pw = sub.add_parser("set-password")
    p_pw.add_argument("email")
    p_pw.add_argument("--generate", action="store_true")
    args = parser.parse_args()
    if args.cmd == "add":
        asyncio.run(add(args.email, args.client, UserRole(args.role)))
    else:
        asyncio.run(set_password(args.email, args.generate))


if __name__ == "__main__":
    main()
