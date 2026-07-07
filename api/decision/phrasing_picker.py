"""Layer 3: phrasing picker.

Given a picked project + door + tone, render one of the user-authored
phrasing templates for that tone, checking against 14 days of send history
so the muse doesn't repeat itself. If nothing new can be rendered, we fall
back to the least-recently-repeated template. If the user has no templates
for this tone at all, we surface the bare door text — the door itself is
the nudge in that case.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.decision.types import Decision
from api.models import Nudge, PhrasingTemplate


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _render(template: str, door: dict, project: dict) -> str:
    """Render a template. Raises KeyError on unknown placeholder."""
    return template.format(
        door=door.get("door", ""),
        project_title=project.get("title", ""),
        why=project.get("why") or "",
    )


def pick_phrasing(
    db_session: Session,
    user_id: int,
    project: dict,
    door: dict,
    tone: str,
    now: Optional[datetime] = None,
) -> Decision:
    """Pick a phrasing for `tone`, or fall back to the bare door text."""
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    freshness_cutoff = now - timedelta(days=14)

    stmt = select(PhrasingTemplate).where(
        PhrasingTemplate.user_id == user_id,
        PhrasingTemplate.tone == tone,
        PhrasingTemplate.active == 1,
    )
    templates: list[PhrasingTemplate] = list(db_session.execute(stmt).scalars())

    if not templates:
        phrasing = door.get("door", "")
        return Decision(
            choice={
                "phrasing": phrasing,
                "phrasing_hash": _sha256(phrasing),
                "template_id": None,
            },
            reason="no active templates for this tone; using bare door",
            score_debug={"considered": []},
        )

    considered: list[dict] = []
    fresh_candidates: list[tuple[PhrasingTemplate, str, str]] = []
    # tuple: (template, rendered_text, phrasing_hash, last_repeat_sent_at)
    stale_candidates: list[tuple[PhrasingTemplate, str, str, str]] = []

    for t in templates:
        try:
            rendered = _render(t.template, door, project)
        except KeyError as ke:
            considered.append(
                {
                    "template_id": t.id,
                    "skipped": True,
                    "reason": f"unknown placeholder: {ke.args[0]}",
                }
            )
            continue

        hash_ = _sha256(rendered)
        # Most recent send of this exact phrasing to this user, if any,
        # inside the 14-day novelty window.
        last_sent = db_session.execute(
            select(Nudge.sent_at)
            .where(
                Nudge.user_id == user_id,
                Nudge.phrasing_hash == hash_,
                Nudge.sent_at > freshness_cutoff.isoformat(),
            )
            .order_by(Nudge.sent_at.desc())
            .limit(1)
        ).scalar_one_or_none()

        if last_sent is None:
            fresh_candidates.append((t, rendered, hash_))
            considered.append(
                {
                    "template_id": t.id,
                    "hash": hash_,
                    "fresh": True,
                }
            )
        else:
            stale_candidates.append((t, rendered, hash_, last_sent))
            considered.append(
                {
                    "template_id": t.id,
                    "hash": hash_,
                    "fresh": False,
                    "last_sent": last_sent,
                }
            )

    if fresh_candidates:
        t, rendered, hash_ = fresh_candidates[0]
        return Decision(
            choice={
                "phrasing": rendered,
                "phrasing_hash": hash_,
                "template_id": t.id,
            },
            reason="fresh phrasing (not sent to this user in the last 14 days)",
            score_debug={"considered": considered},
        )

    if stale_candidates:
        # All templates repeat within 14 days — pick the one whose most
        # recent send is oldest (least-recently-used).
        stale_candidates.sort(key=lambda x: x[3])
        t, rendered, hash_, last_sent = stale_candidates[0]
        return Decision(
            choice={
                "phrasing": rendered,
                "phrasing_hash": hash_,
                "template_id": t.id,
            },
            reason=(
                "all templates repeat within 14 days; "
                f"picked least-recently-used (last sent {last_sent})"
            ),
            score_debug={"considered": considered},
        )

    # Every template raised KeyError. Fall back to the bare door.
    phrasing = door.get("door", "")
    return Decision(
        choice={
            "phrasing": phrasing,
            "phrasing_hash": _sha256(phrasing),
            "template_id": None,
        },
        reason="all templates had unknown placeholders; using bare door",
        score_debug={"considered": considered},
    )
