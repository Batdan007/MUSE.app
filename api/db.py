"""Database plumbing for Muse.

SQLAlchemy 2.x declarative style, SQLite at ./muse.db for v1. The Postgres
migration lives on the other side of Alembic and is intentionally deferred.
"""

from __future__ import annotations

import os
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./muse.db")

# `check_same_thread=False` is a SQLite-only concession so FastAPI's default
# thread pool can share the connection. Removed automatically once we move
# to Postgres because that arg only exists for SQLite.
_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=_connect_args, future=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


def get_session() -> Iterator[Session]:
    """FastAPI dependency that yields a scoped session and always closes it."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
