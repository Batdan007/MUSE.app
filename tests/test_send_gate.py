"""send_gate: blocks quiet hours, active session, 3-ignored backoff,
and allows in the clear."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from api.decision.send_gate import should_send
from api.models import Nudge, Session as SessionRow


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def test_blocks_during_quiet_hours(db_session, sample_user_id):
    # 2026-03-04 05:00 UTC == 23:00 Chicago (previous day) -> quiet hours
    now = datetime(2026, 3, 4, 5, 0, 0, tzinfo=timezone.utc)

    result = should_send(db_session, sample_user_id, now=now, tz="America/Chicago")

    assert result.choice is False
    assert "quiet hours" in result.reason


def test_blocks_during_active_session(db_session, sample_user_id, utcnow):
    # Session started 10 minutes ago and still open (ended_at is None).
    started = (utcnow - timedelta(minutes=10)).isoformat()
    db_session.add(
        SessionRow(
            user_id=sample_user_id,
            project_id=1,
            started_at=started,
            ended_at=None,
            wins_count=0,
        )
    )
    db_session.commit()

    result = should_send(db_session, sample_user_id, now=utcnow, tz="America/Chicago")

    assert result.choice is False
    assert "active session" in result.reason


def test_blocks_after_3_ignored_within_backoff_window(
    db_session, sample_user_id, utcnow
):
    # Three ignored nudges, most recent 1 hour ago -> within 4h backoff.
    for i, offset in enumerate([1, 2, 3]):  # 1h, 2h, 3h ago
        sent = (utcnow - timedelta(hours=offset)).isoformat()
        db_session.add(
            Nudge(
                user_id=sample_user_id,
                channel="mobile_push",
                tone="gentle",
                phrasing=f"phrasing {i}",
                phrasing_hash=f"hash{i}",
                sent_at=sent,
                response="ignored",
                responded_at=sent,
            )
        )
    db_session.commit()

    result = should_send(db_session, sample_user_id, now=utcnow, tz="America/Chicago")

    assert result.choice is False
    assert "backing off" in result.reason or "ignored" in result.reason


def test_allows_in_the_clear(db_session, sample_user_id, utcnow):
    # No sessions, no recent nudges, mid-afternoon Chicago time.
    result = should_send(db_session, sample_user_id, now=utcnow, tz="America/Chicago")

    assert result.choice is True
    assert "clear" in result.reason
