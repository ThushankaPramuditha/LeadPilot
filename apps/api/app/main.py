"""FastAPI app factory."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.internal_auth import router as internal_auth_router
from app.api.router import api_router
from app.api.webhooks import webhook_router
from app.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.monitoring import init_sentry, readiness


def create_app() -> FastAPI:
    configure_logging()
    init_sentry("api")
    app = FastAPI(title="LeadPilot API", version="0.1.0")
    register_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().cors_origins,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.include_router(api_router, prefix="/api/v1")
    app.include_router(webhook_router, prefix="/webhooks")
    app.include_router(internal_auth_router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        """Liveness: the process answers."""
        return {"status": "ok"}

    @app.get("/health/ready", response_model=None)
    async def ready() -> JSONResponse:
        """Readiness: the database and Redis answer. 503 otherwise."""
        checks = await readiness()
        ok = all(v == "ok" for v in checks.values())
        return JSONResponse({"status": "ok" if ok else "unavailable", **checks}, 200 if ok else 503)

    return app


app = create_app()
