"""GET /users, POST /users/invite, PATCH /users/{id}."""

from fastapi import APIRouter

router = APIRouter(tags=["users"])
