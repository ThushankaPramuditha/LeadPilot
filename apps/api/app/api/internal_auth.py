"""Sign-in endpoints called only by the Next.js server (Auth.js), never by browsers.

Protected by the shared ``INTERNAL_API_KEY`` header and hidden from the OpenAPI
schema. They return who the user is; the session itself lives in Auth.js.
"""

import hmac
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from app.config import get_settings
from app.services import auth as auth_service


def require_internal_key(
    x_internal_key: Annotated[str | None, Header()] = None,
) -> None:
    expected = get_settings().internal_api_key
    if not expected or not x_internal_key or not hmac.compare_digest(x_internal_key, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid internal key")


router = APIRouter(
    prefix="/internal/auth",
    include_in_schema=False,
    dependencies=[Depends(require_internal_key)],
)


class PasswordLogin(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=200)


class GoogleLogin(BaseModel):
    google_sub: str = Field(min_length=1, max_length=255)
    email: str = Field(max_length=320)
    email_verified: bool


class SessionUserOut(BaseModel):
    id: uuid.UUID
    email: str
    client_id: uuid.UUID
    role: str


@router.post("/password", response_model=SessionUserOut)
async def password(body: PasswordLogin) -> SessionUserOut:
    try:
        user = await auth_service.password_login(body.email, body.password)
    except auth_service.LoginRejected as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from None
    return SessionUserOut(**user.__dict__)


@router.post("/google", response_model=SessionUserOut)
async def google(body: GoogleLogin) -> SessionUserOut:
    try:
        user = await auth_service.google_login(body.google_sub, body.email, body.email_verified)
    except auth_service.LoginRejected as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from None
    return SessionUserOut(**user.__dict__)
