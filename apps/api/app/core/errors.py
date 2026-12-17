"""Domain exceptions and their HTTP mapping."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class DomainError(Exception):
    """Base class for expected business errors."""

    status_code = 400


class NotFound(DomainError):
    """Missing, or belongs to another tenant (never reveal which)."""

    status_code = 404


class PermissionDenied(DomainError):
    status_code = 403


class InvalidTransition(DomainError):
    """Raised by services.lead_status.transition for a transition not in §6.1."""

    status_code = 409


async def _domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DomainError)
    return JSONResponse({"detail": str(exc) or type(exc).__name__}, status_code=exc.status_code)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error_handler)
