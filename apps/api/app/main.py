"""FastAPI app factory."""

from fastapi import FastAPI

from app.api.router import api_router
from app.api.webhooks import webhook_router
from app.core.errors import register_error_handlers


def create_app() -> FastAPI:
    app = FastAPI(title="LeadPilot API", version="0.1.0")
    register_error_handlers(app)
    app.include_router(api_router, prefix="/api/v1")
    app.include_router(webhook_router, prefix="/webhooks")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
