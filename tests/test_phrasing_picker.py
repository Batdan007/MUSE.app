"""phrasing_picker: picks fresh, falls back to least-recently-used when
all repeat, uses bare door when no templates exist for tone."""

from __future__ import annotations

import hashlib
from datetime import timedelta

from api.decision.phrasing_picker import pick_phrasing
from api.models import Nudge, PhrasingTemplate


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _make_template(session, user_id, tone, template, active=1):
    t = PhrasingTemplate(
        user_id=user_id,
        tone=tone,
        template=template,
        active=active,
        created_at="2026-01-01T00:00:00+00:00",
    )
    session.add(t)
    session.commit()
    session.refresh(t)
    return t


def test_picks_fresh_template_when_one_exists(
    db_session, sample_user_id, utcnow
):
    t = _make_template(
        db_session,
        sample_user_id,
        "gentle",
        "Hey — {door} for {project_title}?",
    )
    project = {"id": 42, "title": "Book", "why": "publish something"}
    door = {"id": 7, "door": "open the manuscript", "est_minutes": 5, "energy_fit": "low"}

    result = pick_phrasing(
        db_session, sample_user_id, project, door, tone="gentle", now=utcnow
    )

    assert result.choice is not None
    assert result.choice["template_id"] == t.id
    assert "open the manuscript" in result.choice["phrasing"]
    assert "Book" in result.choice["phrasing"]
    assert "fresh" in result.reason


def test_falls_back_to_least_recently_used_when_all_repeat(
    db_session, sample_user_id, utcnow
):
    t1 = _make_template(db_session, sample_user_id, "gentle", "one — {door}")
    t2 = _make_template(db_session, sample_user_id, "gentle", "two — {door}")

    project = {"id": 1, "title": "P", "why": "w"}
    door = {"id": 1, "door": "start", "est_minutes": 5, "energy_fit": "low"}

    rendered1 = "one — start"
    rendered2 = "two — start"

    # Both were sent within the 14-day window; t2 more recently than t1.
    older_send = (utcnow - timedelta(days=10)).isoformat()
    newer_send = (utcnow - timedelta(days=2)).isoformat()
    db_session.add(
        Nudge(
            user_id=sample_user_id,
            channel="mobile_push",
            tone="gentle",
            phrasing=rendered1,
            phrasing_hash=_sha256(rendered1),
            sent_at=older_send,
        )
    )
    db_session.add(
        Nudge(
            user_id=sample_user_id,
            channel="mobile_push",
            tone="gentle",
            phrasing=rendered2,
            phrasing_hash=_sha256(rendered2),
            sent_at=newer_send,
        )
    )
    db_session.commit()

    result = pick_phrasing(
        db_session, sample_user_id, project, door, tone="gentle", now=utcnow
    )

    # t1's phrasing was sent longer ago -> it's the least-recently-used pick
    assert result.choice["template_id"] == t1.id
    assert "least-recently-used" in result.reason


def test_uses_bare_door_when_no_templates_for_tone(
    db_session, sample_user_id, utcnow
):
    # No templates at all.
    project = {"id": 1, "title": "P", "why": "w"}
    door = {"id": 1, "door": "just start the thing", "est_minutes": 5, "energy_fit": "low"}

    result = pick_phrasing(
        db_session, sample_user_id, project, door, tone="stern", now=utcnow
    )

    assert result.choice is not None
    assert result.choice["template_id"] is None
    assert result.choice["phrasing"] == "just start the thing"
    assert "no active templates" in result.reason
