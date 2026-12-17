"""Review queue: list, approve, reject, edit (QA-01–04)."""

from fastapi import APIRouter

router = APIRouter(tags=["review"])
