"""`users` table (§6)."""

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, str_enum
from app.models.enums import UserRole


class User(TenantMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True)
    role: Mapped[UserRole] = mapped_column(
        str_enum(UserRole, "user_role"), default=UserRole.CLIENT_USER
    )
    # Subject (`sub`) from the auth provider's JWT. Null until an invited user signs in.
    auth_provider_id: Mapped[str | None] = mapped_column(String(255), unique=True)
