"""SQLAlchemy 2.x declarative models for Muse v1.

Mirrors schema/schema.sql exactly. Timestamps are stored as ISO-8601 strings
(TEXT) so we don't fight SQLite/Postgres timezone differences at the storage
layer; parsing happens in the API layer.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.db import Base


class Project(Base):
    """The umbrella. One row per project a user is trying to move forward."""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    # The deep reason. Muse cites this when energy is low.
    why: Mapped[Optional[str]] = mapped_column(Text)
    # active | parked | archived
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    # Free text: "what does done look like?"
    success_shape: Mapped[Optional[str]] = mapped_column(Text)
    parked_reason: Mapped[Optional[str]] = mapped_column(Text)
    parked_at: Mapped[Optional[str]] = mapped_column(Text)
    last_touched_at: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    next_actions: Mapped[list["NextAction"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


class NextAction(Base):
    """The atom. A 5-minute door."""

    __tablename__ = "next_actions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    # Verb-phrased ("open the file", "email vendor")
    door: Mapped[str] = mapped_column(Text, nullable=False)
    est_minutes: Mapped[Optional[int]] = mapped_column()
    # low | medium | high
    energy_fit: Mapped[str] = mapped_column(Text, nullable=False)
    # open | done | stale | deleted
    status: Mapped[str] = mapped_column(Text, nullable=False, default="open")
    # How many times we've offered it. Rotates to stale after N ignores.
    surface_count: Mapped[int] = mapped_column(nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    completed_at: Mapped[Optional[str]] = mapped_column(Text)

    project: Mapped["Project"] = relationship(back_populates="next_actions")

    __table_args__ = (
        # Powers the core surfacing query: cheapest open door in this project
        # that fits the user's current energy and hasn't been shown too often.
        Index(
            "idx_next_actions_surface",
            "project_id",
            "status",
            "energy_fit",
            "surface_count",
        ),
    )


class Session(Base):
    """Activation events. The real success metric."""

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(nullable=False)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    started_at: Mapped[str] = mapped_column(Text, nullable=False)
    ended_at: Mapped[Optional[str]] = mapped_column(Text)
    # low | medium | high
    energy_at_start: Mapped[Optional[str]] = mapped_column(Text)
    # FK, nullable. Critical -- this is the learning loop.
    triggered_by_nudge_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("nudges.id", ondelete="SET NULL")
    )
    wins_count: Mapped[int] = mapped_column(nullable=False, default=0)


class Nudge(Base):
    """Every message the muse sends."""

    __tablename__ = "nudges"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(nullable=False)
    # Nullable: some nudges are "pick something", not tied to a project.
    project_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL")
    )
    # mobile_push | desktop | voice | in_app
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    tone: Mapped[Optional[str]] = mapped_column(Text)
    phrasing: Mapped[str] = mapped_column(Text, nullable=False)
    # For novelty dedupe against recent sends.
    phrasing_hash: Mapped[str] = mapped_column(Text, nullable=False)
    sent_at: Mapped[str] = mapped_column(Text, nullable=False)
    responded_at: Mapped[Optional[str]] = mapped_column(Text)
    # session_started | snoozed | dismissed | ignored
    response: Mapped[Optional[str]] = mapped_column(Text)
    # After this instant, no response = ignored.
    outcome_window_ends_at: Mapped[Optional[str]] = mapped_column(Text)

    __table_args__ = (
        # Novelty check: have we said this phrasing to this user recently?
        Index(
            "idx_nudges_novelty",
            "user_id",
            "phrasing_hash",
            "sent_at",
        ),
    )


class Win(Base):
    """Completed doors. Fuel for the digest and celebration."""

    __tablename__ = "wins"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(nullable=False)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    next_action_id: Mapped[int] = mapped_column(
        ForeignKey("next_actions.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[int] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    completed_at: Mapped[str] = mapped_column(Text, nullable=False)
    # nothing | small | real | huge
    felt_like: Mapped[Optional[str]] = mapped_column(Text)


class PhrasingTemplate(Base):
    """User-authored nudge text keyed by tone.

    The muse's voice belongs to the user. Each template may reference
    `{door}`, `{project_title}`, and `{why}` placeholders; the phrasing
    picker renders one that hasn't been sent to this user in the last
    14 days.
    """

    __tablename__ = "phrasing_templates"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(nullable=False)
    tone: Mapped[str] = mapped_column(Text, nullable=False)
    template: Mapped[str] = mapped_column(Text, nullable=False)
    # SQLite has no bool -- 1/0 int for parity with schema.sql.
    active: Mapped[int] = mapped_column(nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        Index(
            "idx_phrasing_active",
            "user_id",
            "tone",
            "active",
        ),
    )


class WeeklyDigest(Base):
    """Friday self-buddy artifact."""

    __tablename__ = "weekly_digests"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(nullable=False)
    # ISO-8601 date (Monday)
    week_start: Mapped[str] = mapped_column(Text, nullable=False)
    # JSON of wins by project
    wins_snapshot: Mapped[Optional[str]] = mapped_column(Text)
    # JSON of active projects with 0 wins this week
    stalled_projects: Mapped[Optional[str]] = mapped_column(Text)
    muse_draft: Mapped[Optional[str]] = mapped_column(Text)
    user_reflection: Mapped[Optional[str]] = mapped_column(Text)
