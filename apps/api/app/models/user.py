"""`users` table (§6)."""

from datetime import datetime

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, str_enum
from app.models.enums import UserRole


class User(TenantMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True)
    role: Mapped[UserRole] = mapped_column(
        str_enum(UserRole, "user_role"), default=UserRole.CLIENT_USER
    )
    # Linked Google account ("google|<google sub>"); set on first Google sign-in.
    auth_provider_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    # Argon2id hash (core.passwords). NULL: the user signs in with Google only.
    password_hash: Mapped[str | None] = mapped_column(Text)
    # Lockout after repeated wrong passwords (services.auth).
    failed_logins: Mapped[int] = mapped_column(default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
