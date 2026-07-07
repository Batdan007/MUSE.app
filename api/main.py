"""Muse FastAPI skeleton.

Minimal but functional endpoints against the v1 SQLite schema:

- GET  /health                              -> liveness
- POST /projects                            -> create a project
- GET  /projects/{project_id}/next-door     -> surface one energy-fit door
- POST /nudges/{nudge_id}/response          -> record how the user reacted

Delivery clients (mobile push, desktop tray, voice) are thin wrappers over
these endpoints. The muse's tone lives in phrasing sent by clients; the
backend owns state, ordering, and the novelty/learning loop.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from api.db import Base, engine, get_session
from api.models import NextAction, Nudge, Project


app = FastAPI(title="Muse", version="0.0.1")


@app.on_event("startup")
def _startup_create_tables() -> None:
    """Create tables on first boot. Alembic takes over once we wire it up."""
    Base.metadata.create_all(bind=engine)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class ProjectCreate(BaseModel):
    user_id: int
    title: str = Field(min_length=1)
    why: Optional[str] = None
    success_shape: Optional[str] = None


class ProjectOut(BaseModel):
    id: int
    user_id: int
    title: str
    why: Optional[str]
    status: str
    success_shape: Optional[str]
    created_at: str


class NextDoorOut(BaseModel):
    id: int
    project_id: int
    door: str
    est_minutes: Optional[int]
    energy_fit: str
    surface_count: int


class NudgeResponseIn(BaseModel):
    response: Literal["session_started", "snoozed", "dismissed", "ignored"]


class NudgeOut(BaseModel):
    id: int
    response: str
    responded_at: str


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    session: OrmSession = Depends(get_session),
) -> ProjectOut:
    now = _now_iso()
    project = Project(
        user_id=payload.user_id,
        title=payload.title,
        why=payload.why,
        success_shape=payload.success_shape,
        status="active",
        last_touched_at=now,
        created_at=now,
    )
    session.add(project)
    session.commit()
    session.refresh(project)
    return ProjectOut(
        id=project.id,
        user_id=project.user_id,
        title=project.title,
        why=project.why,
        status=project.status,
        success_shape=project.success_shape,
        created_at=project.created_at,
    )


@app.get("/projects/{project_id}/next-door", response_model=NextDoorOut)
def get_next_door(
    project_id: int,
    energy: Literal["low", "medium", "high"] = Query(...),
    session: OrmSession = Depends(get_session),
) -> NextDoorOut:
    """Return one open next-action that fits the user's current energy.

    Ordering: fewest offers first (surface_count ASC), then oldest first
    (created_at ASC). Increments surface_count on serve so the muse won't
    just re-offer the same door over and over.
    """
    stmt = (
        select(NextAction)
        .where(
            NextAction.project_id == project_id,
            NextAction.status == "open",
            NextAction.energy_fit == energy,
        )
        .order_by(NextAction.surface_count.asc(), NextAction.created_at.asc())
        .limit(1)
    )
    action = session.execute(stmt).scalar_one_or_none()
    if action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="no open door matches that energy for this project",
        )

    action.surface_count = action.surface_count + 1
    session.commit()
    session.refresh(action)

    return NextDoorOut(
        id=action.id,
        project_id=action.project_id,
        door=action.door,
        est_minutes=action.est_minutes,
        energy_fit=action.energy_fit,
        surface_count=action.surface_count,
    )


@app.post("/nudges/{nudge_id}/response", response_model=NudgeOut)
def record_nudge_response(
    nudge_id: int,
    payload: NudgeResponseIn,
    session: OrmSession = Depends(get_session),
) -> NudgeOut:
    nudge = session.get(Nudge, nudge_id)
    if nudge is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="nudge not found",
        )

    nudge.response = payload.response
    nudge.responded_at = _now_iso()
    session.commit()
    session.refresh(nudge)

    return NudgeOut(
        id=nudge.id,
        response=nudge.response,
        responded_at=nudge.responded_at,
    )
