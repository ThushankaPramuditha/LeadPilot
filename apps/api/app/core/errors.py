"""Domain exceptions and their HTTP mapping."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class DomainError(Exception):
    """Base class for expected business errors."""

    status_code = 400


class NotFound(DomainError):
    """Missing, or belongs to another tenant (never reveal which)."""

    status_code = 404


class Unauthenticated(DomainError):
    """Missing or wrong credentials (e.g. a webhook secret)."""

    status_code = 401


class PayloadTooLarge(DomainError):
    status_code = 413


class PermissionDenied(DomainError):
    status_code = 403


class InvalidTransition(DomainError):
    """Raised by services.lead_status.transition for a transition not in §6.1."""

    status_code = 409


class Conflict(DomainError):
    """The data changed since the caller read it (e.g. a newer version exists)."""

    status_code = 409


class Unprocessable(DomainError):
    """The request is well-formed but cannot be done (e.g. a key the provider rejects)."""

    status_code = 422


class UpstreamUnavailable(DomainError):
    """An external service (OpenAI, a provider) failed or could not be reached."""

    status_code = 502


async def _domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DomainError)
    return JSONResponse({"detail": str(exc) or type(exc).__name__}, status_code=exc.status_code)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error_handler)
