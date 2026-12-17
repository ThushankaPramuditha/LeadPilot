"""GET /admin/clients, GET /admin/costs (platform admin only)."""

from fastapi import APIRouter

router = APIRouter(tags=["admin"])
