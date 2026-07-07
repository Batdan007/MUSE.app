"""Muse FastAPI skeleton.

Endpoints against the v1 SQLite schema, delegating to the decision engine
where scoring / rotation matters:

- GET  /health                              -> liveness
- POST /projects                            -> create a project
- GET  /projects/{project_id}/next-door     -> surface one energy-fit door
- POST /nudges                              -> record a sent nudge
- POST /nudges/{nudge_id}/response          -> record how the user reacted
- POST /decide/next-nudge                   -> full pipeline, returns a
                                               *proposed* nudge (no insert)

Delivery clients (mobile push, desktop tray, voice) are thin wrappers over
these endpoints. The muse's tone lives in phrasing sent by clients; the
backend owns state, ordering, and the novelty/learning loop.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as OrmSession

from api.db import Base, engine, get_session
from api.decision import (
    pick_door,
    pick_phrasing,
    pick_project,
    should_send,
)
from api.models import Nudge, Project


app = FastAPI(title="Muse", version="0.1.0")


@app.on_event("startup")
def _startup_create_tables() -> None:
    """Create tables on first boot. Alembic takes over once we wire it up."""
    Base.metadata.create_all(bind=engine)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(ts: Optional[str]) -> datetime:
    """Parse an ISO-8601 string, defaulting to `now` when None."""
    if ts is None:
        return datetime.now(timezone.utc)
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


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
    reason: str


class NudgeResponseIn(BaseModel):
    response: Literal["session_started", "snoozed", "dismissed", "ignored"]


class NudgeOut(BaseModel):
    id: int
    response: str
    responded_at: str


class NudgeCreate(BaseModel):
    """Record a nudge that was actually sent to the user.

    Called by the client after successfully delivering (push/desktop/etc.).
    The decision endpoint returns a *proposed* nudge; this endpoint is
    what makes it real for novelty tracking and the learning loop.
    """

    user_id: int
    project_id: Optional[int] = None
    channel: Literal["mobile_push", "desktop", "voice", "in_app"]
    tone: Optional[str] = None
    phrasing: str
    phrasing_hash: str
    outcome_window_ends_at: Optional[str] = None


class NudgeCreateOut(BaseModel):
    id: int
    sent_at: str


class NextNudgeIn(BaseModel):
    user_id: int
    energy: Literal["low", "medium", "high"]
    tone: str
    now: Optional[str] = None


class NextNudgeOut(BaseModel):
    should_send: bool
    project: Optional[dict[str, Any]] = None
    door: Optional[dict[str, Any]] = None
    phrasing: Optional[str] = None
    phrasing_hash: Optional[str] = None
    template_id: Optional[int] = None
    reasoning: dict[str, Optional[str]]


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

    Delegates to the door_picker layer of the decision engine so the same
    rotation/energy/age scoring runs everywhere. Increments surface_count
    on the winner.
    """
    decision = pick_door(session, project_id, energy)
    if decision.choice is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=decision.reason,
        )

    choice = decision.choice
    # After pick_door commits the surface_count increment we need the
    # freshly-updated value; easiest is to look at the score_debug for
    # the winner id (which reflects pre-increment) and add 1, or refetch.
    # Simpler: refetch by id so we return the truth-of-record.
    from api.models import NextAction  # local import avoids cycles at import time
    action = session.get(NextAction, choice["id"])
    return NextDoorOut(
        id=action.id,
        project_id=action.project_id,
        door=action.door,
        est_minutes=action.est_minutes,
        energy_fit=action.energy_fit,
        surface_count=action.surface_count,
        reason=decision.reason,
    )


@app.post("/nudges", response_model=NudgeCreateOut, status_code=status.HTTP_201_CREATED)
def create_nudge(
    payload: NudgeCreate,
    session: OrmSession = Depends(get_session),
) -> NudgeCreateOut:
    """Record a nudge that was actually delivered.

    Clients call this AFTER they've fired the push / rendered the tray
    blip / spoken the voice line. The decision engine's `/decide/next-nudge`
    endpoint returns a proposal only; this is what closes the loop.
    """
    now = _now_iso()
    nudge = Nudge(
        user_id=payload.user_id,
        project_id=payload.project_id,
        channel=payload.channel,
        tone=payload.tone,
        phrasing=payload.phrasing,
        phrasing_hash=payload.phrasing_hash,
        sent_at=now,
        outcome_window_ends_at=payload.outcome_window_ends_at,
    )
    session.add(nudge)
    session.commit()
    session.refresh(nudge)
    return NudgeCreateOut(id=nudge.id, sent_at=nudge.sent_at)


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


@app.post("/decide/next-nudge", response_model=NextNudgeOut)
def decide_next_nudge(
    payload: NextNudgeIn,
    session: OrmSession = Depends(get_session),
) -> NextNudgeOut:
    """Run the full decision pipeline and return a *proposed* nudge.

    Does NOT insert a `nudges` row -- that's the client's job (POST /nudges)
    after actually delivering. Returns partial reasoning if any layer bails.
    """
    now = _parse_iso(payload.now)
    reasoning: dict[str, Optional[str]] = {
        "send_gate": None,
        "project": None,
        "door": None,
        "phrasing": None,
    }

    # 1. Send gate
    gate = should_send(session, payload.user_id, now=now)
    reasoning["send_gate"] = gate.reason
    if gate.choice is not True:
        return NextNudgeOut(should_send=False, reasoning=reasoning)

    # 2. Project picker
    proj_decision = pick_project(session, payload.user_id, now=now)
    reasoning["project"] = proj_decision.reason
    if proj_decision.choice is None:
        return NextNudgeOut(should_send=False, reasoning=reasoning)
    project = proj_decision.choice

    # 3. Door picker
    door_decision = pick_door(session, project["id"], payload.energy)
    reasoning["door"] = door_decision.reason
    if door_decision.choice is None:
        return NextNudgeOut(
            should_send=False,
            project=project,
            reasoning=reasoning,
        )
    door = door_decision.choice

    # 4. Phrasing picker
    phrasing_decision = pick_phrasing(
        session,
        payload.user_id,
        project=project,
        door=door,
        tone=payload.tone,
        now=now,
    )
    reasoning["phrasing"] = phrasing_decision.reason
    phrasing_choice = phrasing_decision.choice or {}

    return NextNudgeOut(
        should_send=True,
        project=project,
        door=door,
        phrasing=phrasing_choice.get("phrasing"),
        phrasing_hash=phrasing_choice.get("phrasing_hash"),
        template_id=phrasing_choice.get("template_id"),
        reasoning=reasoning,
    )
