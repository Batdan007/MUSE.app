"""Layer 2: project picker.

Given a user, pick which active project deserves the next nudge. The muse
prefers streak-breakers (0 wins in the last week) and avoids oversaturating
a project already touched today. Projects sitting untouched for 2+ weeks
get a *negative* score — they need parking, not nagging.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import and_, exists, func, select
from sqlalchemy.orm import Session

from api.decision.types import Decision
from api.models import NextAction, Project, Session as SessionRow, Win


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if ts is None:
        return None
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def pick_project(
    db_session: Session,
    user_id: int,
    now: Optional[datetime] = None,
) -> Decision:
    """Pick one active project with fresh open doors for `user_id`.

    Scoring:
        +5   if 0 wins in the last 7 days (streak breaker)
        -8   if >=1 session already started today (don't oversaturate)
        +3   if last_touched_at > 3 days ago
        -6   further penalty if last_touched_at > 14 days ago
             (net -3 with the +3 above — probably needs parking, not nagging)

    Ties broken by oldest `last_touched_at` (rescue the most-forgotten).
    Returns `choice=None` if no project has any fresh open door
    (surface_count < 5).
    """
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    # v1 midnight boundary: UTC. Timezone handling is send_gate's problem.
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_ago = now - timedelta(days=7)

    # 1. Active projects for this user.
    stmt = select(Project).where(
        Project.user_id == user_id,
        Project.status == "active",
    )
    projects: list[Project] = list(db_session.execute(stmt).scalars())

    # 2. Filter to those with at least one open door and surface_count < 5.
    fresh_projects: list[Project] = []
    for p in projects:
        has_fresh = db_session.execute(
            select(
                exists().where(
                    and_(
                        NextAction.project_id == p.id,
                        NextAction.status == "open",
                        NextAction.surface_count < 5,
                    )
                )
            )
        ).scalar()
        if has_fresh:
            fresh_projects.append(p)

    if not fresh_projects:
        return Decision(
            choice=None,
            reason="no active projects with fresh open doors",
            score_debug={"candidates": []},
        )

    scored: list[tuple[Project, float, dict]] = []
    for p in fresh_projects:
        # wins in the last 7 days for this project
        wins_last_week = (
            db_session.execute(
                select(func.count(Win.id)).where(
                    Win.project_id == p.id,
                    Win.completed_at >= week_ago.isoformat(),
                )
            ).scalar()
            or 0
        )
        # sessions today (UTC midnight boundary)
        sessions_today = (
            db_session.execute(
                select(func.count(SessionRow.id)).where(
                    SessionRow.project_id == p.id,
                    SessionRow.started_at >= day_start.isoformat(),
                )
            ).scalar()
            or 0
        )

        components: dict[str, float] = {}
        score: float = 0.0
        if wins_last_week == 0:
            score += 5
            components["streak_breaker"] = 5
        if sessions_today >= 1:
            score -= 8
            components["oversaturation"] = -8

        touched = _parse_iso(p.last_touched_at)
        age_days: Optional[float] = None
        if touched is not None:
            age = now - touched
            age_days = age.total_seconds() / 86400
            if age > timedelta(days=3):
                score += 3
                components["stale_3d"] = 3
            if age > timedelta(days=14):
                score -= 6
                components["forgotten_14d"] = -6

        scored.append(
            (
                p,
                score,
                {
                    "id": p.id,
                    "title": p.title,
                    "score": score,
                    "wins_last_week": wins_last_week,
                    "sessions_today": sessions_today,
                    "age_days_since_touched": age_days,
                    "components": components,
                },
            )
        )

    # Sort by score desc, break ties by oldest last_touched_at
    # (None counts as "very old").
    def _touched_key(p: Project) -> str:
        return p.last_touched_at or ""

    scored.sort(key=lambda t: (-t[1], _touched_key(t[0])))
    winner, win_score, win_debug = scored[0]

    # Build a specific reason.
    reasons: list[str] = []
    if win_debug["wins_last_week"] == 0:
        reasons.append("zero wins this week")
    if win_debug["sessions_today"] == 0:
        reasons.append("no session yet today")
    if win_debug["age_days_since_touched"] is not None:
        d = int(win_debug["age_days_since_touched"])
        if d >= 14:
            reasons.append(f"untouched {d} days — flagging for possible parking")
        elif d >= 3:
            reasons.append(f"last touched {d} days ago")
    if not reasons:
        reasons.append("highest score among fresh projects")
    reason = ", ".join(reasons)

    return Decision(
        choice={
            "id": winner.id,
            "title": winner.title,
            "why": winner.why,
        },
        reason=reason,
        score_debug={"candidates": [d for _, _, d in scored]},
    )
