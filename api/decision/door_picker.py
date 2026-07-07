"""Layer 1: door picker.

Given a project and the user's current energy, pick one open 5-minute door
to surface. Rotation is king — the freshest door (lowest surface_count)
that fits the energy wins. Age gives a small rescue bonus so stalled doors
get pulled back into the light.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.decision.types import Decision
from api.models import NextAction


# Energy adjacency map: low<->medium and medium<->high are one step apart.
_ADJACENT: dict[str, set[str]] = {
    "low": {"medium"},
    "medium": {"low", "high"},
    "high": {"medium"},
}


def _energy_score(candidate_energy: str, want_energy: str) -> int:
    """+10 exact, +5 adjacent, -5 far."""
    if candidate_energy == want_energy:
        return 10
    if candidate_energy in _ADJACENT.get(want_energy, set()):
        return 5
    return -5


def _parse_iso(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp string, tolerating trailing Z."""
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def pick_door(
    db_session: Session,
    project_id: int,
    energy: Literal["low", "medium", "high"],
) -> Decision:
    """Pick one open next-action for `project_id` matching `energy`.

    Filters: status='open' AND surface_count < 5 (5 = stale threshold, no
    side-effect status flip here — that's a separate job).

    Scoring per candidate:
        -3 * surface_count           # rotation is king
        +/-  energy fit (10/5/-5)    # exact/adjacent/far
        -0.3 * est_minutes           # cheaper doors first
        + 2 if created_at > 7d ago   # rescue stalled doors

    Ties broken by oldest `created_at`. Winner has `surface_count`
    incremented and committed before we return.
    """
    now = datetime.now(timezone.utc)
    stale_threshold = 5

    stmt = (
        select(NextAction)
        .where(
            NextAction.project_id == project_id,
            NextAction.status == "open",
            NextAction.surface_count < stale_threshold,
        )
    )
    candidates: list[NextAction] = list(db_session.execute(stmt).scalars())

    if not candidates:
        return Decision(
            choice=None,
            reason="no open doors below stale threshold for this project",
            score_debug={"candidates": []},
        )

    scored: list[tuple[NextAction, float, dict]] = []
    for c in candidates:
        rotation = -3 * c.surface_count
        efit = _energy_score(c.energy_fit, energy)
        minutes_penalty = -0.3 * (c.est_minutes or 0)
        age_bonus = 0
        try:
            created = _parse_iso(c.created_at)
            if now - created > timedelta(days=7):
                age_bonus = 2
        except Exception:
            created = now

        score = rotation + efit + minutes_penalty + age_bonus
        scored.append(
            (
                c,
                score,
                {
                    "id": c.id,
                    "score": score,
                    "surface_count": c.surface_count,
                    "energy_fit": c.energy_fit,
                    "est_minutes": c.est_minutes,
                    "components": {
                        "rotation": rotation,
                        "energy": efit,
                        "minutes": minutes_penalty,
                        "age_bonus": age_bonus,
                    },
                },
            )
        )

    # Sort by score desc, break ties by oldest created_at asc.
    scored.sort(key=lambda t: (-t[1], t[0].created_at))
    winner, win_score, win_debug = scored[0]

    # Build a specific reason string.
    parts: list[str] = []
    if winner.surface_count == 0:
        parts.append("never offered before")
    elif winner.surface_count == 1:
        parts.append("served only 1x")
    else:
        parts.append(f"served {winner.surface_count}x so far")
    if winner.energy_fit == energy:
        parts.append("matches your energy exactly")
    elif winner.energy_fit in _ADJACENT.get(energy, set()):
        parts.append(f"one step off your energy ({winner.energy_fit} vs {energy})")
    try:
        created = _parse_iso(winner.created_at)
        age_days = (now - created).days
        if age_days >= 7:
            parts.append(f"hasn't been touched in {age_days} days")
    except Exception:
        pass
    reason = ", ".join(parts) if parts else "highest score"

    # Increment surface_count on the winner.
    winner.surface_count = winner.surface_count + 1
    db_session.commit()
    db_session.refresh(winner)

    return Decision(
        choice={
            "id": winner.id,
            "door": winner.door,
            "est_minutes": winner.est_minutes,
            "energy_fit": winner.energy_fit,
        },
        reason=reason,
        score_debug={"candidates": [d for _, _, d in scored]},
    )
