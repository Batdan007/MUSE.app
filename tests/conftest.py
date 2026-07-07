"""Test fixtures.

Spins up an in-memory SQLite for each test, creates the full v1.1 schema
via SQLAlchemy metadata, and yields a fresh Session. Users table isn't
populated -- `user_id` is stored as INTEGER without a users table in v1,
so tests just pass a plain int.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from api.db import Base
# Import models so they register on Base.metadata.
from api import models  # noqa: F401


@pytest.fixture
def db_session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def sample_user_id() -> int:
    return 1


@pytest.fixture
def utcnow() -> datetime:
    """A stable 'now' for tests. Fixed to a weekday afternoon in Chicago."""
    # 2026-03-04 20:00 UTC == 14:00 Chicago (afternoon, well outside quiet hours)
    return datetime(2026, 3, 4, 20, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def hours_ago(utcnow):
    """Returns a helper: hours_ago(n) -> iso string n hours before utcnow."""
    def _fn(n: float) -> str:
        return (utcnow - timedelta(hours=n)).isoformat()
    return _fn


@pytest.fixture
def days_ago(utcnow):
    def _fn(n: float) -> str:
        return (utcnow - timedelta(days=n)).isoformat()
    return _fn
