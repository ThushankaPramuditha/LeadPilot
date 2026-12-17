"""Local development login, until a real auth provider (Clerk / Auth.js) is wired up.

Creates (once) an RSA key pair in apps/api/.dev/, a "Dev Company" client and an admin
user, then prints a 30-day token for the web app. Refuses to run unless APP_ENV is
"development". Run from apps/api:

    .venv/Scripts/python scripts/dev_setup.py
"""

import asyncio
import sys
import time
from pathlib import Path

import jwt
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
DEV_SUB = "dev|admin"
DEV_EMAIL = "admin@dev.leadpilot.local"


def ensure_keys() -> rsa.RSAPrivateKey:
    DEV_DIR.mkdir(exist_ok=True)
    if PRIVATE_KEY.exists():
        key = serialization.load_pem_private_key(PRIVATE_KEY.read_bytes(), password=None)
        assert isinstance(key, rsa.RSAPrivateKey)
        return key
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
    return key


async def ensure_user() -> User:
    async with system_session() as db:
        user = await db.scalar(select(User).where(User.auth_provider_id == DEV_SUB))
        if user:
            return user
        client = Client(name="Dev Company")
        db.add(client)
        await db.flush()
        user = User(
            client_id=client.id,
            email=DEV_EMAIL,
            role=UserRole.CLIENT_ADMIN,
            auth_provider_id=DEV_SUB,
        )
        db.add(user)
        await db.commit()
        return user


def main() -> None:
    settings = get_settings()
    if settings.app_env != "development":
        sys.exit(f"Refusing to run: APP_ENV is {settings.app_env!r}, not 'development'")
    key = ensure_keys()
    user = asyncio.run(ensure_user())
    claims = {"sub": DEV_SUB, "exp": int(time.time()) + 30 * 24 * 3600}
    if settings.auth_audience:
        claims["aud"] = settings.auth_audience
    token = jwt.encode(claims, key, algorithm="RS256")

    print(f"Dev user: {user.email} (client {user.client_id})\n")
    print("1. In the root .env set:")
    print(f"   AUTH_DEV_PUBLIC_KEY_PATH={PUBLIC_KEY.as_posix()}\n")
    print("2. In apps/web/.env.local set:")
    print(f"   NEXT_PUBLIC_DEV_TOKEN={token}")


if __name__ == "__main__":
    main()
