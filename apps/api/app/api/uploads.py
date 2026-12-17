"""POST /uploads/leads, POST /uploads/suppressions."""

from fastapi import APIRouter

router = APIRouter(tags=["uploads"])
