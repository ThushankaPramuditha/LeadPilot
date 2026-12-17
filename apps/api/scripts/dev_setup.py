"""Local development setup for sign-in.

Creates (once) the RSA key pair the Next.js server signs API tokens with
(apps/api/.dev/, gitignored) and a "Dev Company" client with an admin user.
Then set that user's password with ``scripts/users.py set-password``.
Run from apps/api:

    .venv/Scripts/python scripts/dev_setup.py
"""

import asyncio
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.core.db import system_session  # noqa: E402
from app.models import Client, User  # noqa: E402
from app.models.enums import UserRole  # noqa: E402

DEV_DIR = Path(__file__).resolve().parents[1] / ".dev"
PRIVATE_KEY = DEV_DIR / "jwt_private.pem"
PUBLIC_KEY = DEV_DIR / "jwt_public.pem"
DEV_EMAIL = "admin@dev.leadpilot.local"


def ensure_keys() -> None:
    DEV_DIR.mkdir(exist_ok=True)
    if PRIVATE_KEY.exists() and PUBLIC_KEY.exists():
        return
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    PRIVATE_KEY.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    PUBLIC_KEY.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )


async def ensure_user() -> User:
    async with system_session() as db:
        user = await db.scalar(select(User).where(User.email == DEV_EMAIL))
        if user:
            return user
        client = Client(name="Dev Company")
        db.add(client)
        await db.flush()
        user = User(client_id=client.id, email=DEV_EMAIL, role=UserRole.CLIENT_ADMIN)
        db.add(user)
        await db.commit()
        return user


def main() -> None:
    if get_settings().app_env != "development":
        sys.exit("Refusing to run: APP_ENV is not 'development'")
    ensure_keys()
    user = asyncio.run(ensure_user())
    print(f"Keys:     {PRIVATE_KEY.as_posix()} (web) / {PUBLIC_KEY.as_posix()} (api)")
    print(f"Dev user: {user.email} (client {user.client_id})")
    print("Next:     .venv/Scripts/python scripts/users.py set-password " + user.email)


if __name__ == "__main__":
    main()
