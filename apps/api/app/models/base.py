"""Declarative base with id (UUID), created_at, updated_at."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
