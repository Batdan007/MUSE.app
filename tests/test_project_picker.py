"""project_picker: picks 0-wins streak-breaker, skips oversaturated,
returns None when no project has fresh open doors."""

from __future__ import annotations

from datetime import timedelta

from api.decision.project_picker import pick_project
from api.models import NextAction, Project, Session as SessionRow, Win


def _make_project(session, user_id, title, last_touched_at, created_at):
    p = Project(
        user_id=user_id,
        title=title,
        why="reason for " + title,
        status="active",
        last_touched_at=last_touched_at,
        created_at=created_at,
    )
    session.add(p)
    session.commit()
    session.refresh(p)
    return p


def _add_fresh_door(session, project_id, created_at):
    a = NextAction(
        project_id=project_id,
        door="open the file",
        est_minutes=5,
        energy_fit="medium",
        status="open",
        surface_count=0,
        created_at=created_at,
    )
    session.add(a)
    session.commit()
    return a


def test_picks_zero_wins_project_over_active_recent(
    db_session, sample_user_id, utcnow, days_ago
):
    # Project A: touched recently, no wins this week -> streak breaker
    a = _make_project(db_session, sample_user_id, "Cold Streak", days_ago(1), days_ago(30))
    _add_fresh_door(db_session, a.id, days_ago(1))

    # Project B: touched recently, has wins this week -> no streak bonus
    b = _make_project(db_session, sample_user_id, "Hot Streak", days_ago(1), days_ago(30))
    _add_fresh_door(db_session, b.id, days_ago(1))
    session_row = SessionRow(
        user_id=sample_user_id,
        project_id=b.id,
        started_at=days_ago(2),
        ended_at=days_ago(2),
        wins_count=1,
    )
    db_session.add(session_row)
    db_session.commit()
    db_session.refresh(session_row)
    win = Win(
        user_id=sample_user_id,
        project_id=b.id,
        next_action_id=1,  # some door
        session_id=session_row.id,
        completed_at=days_ago(2),
    )
    db_session.add(win)
    db_session.commit()

    result = pick_project(db_session, sample_user_id, now=utcnow)

    assert result.choice is not None
    assert result.choice["id"] == a.id
    assert "zero wins this week" in result.reason


def test_skips_project_with_session_started_today(
    db_session, sample_user_id, utcnow, days_ago
):
    # Project A: has a session today -> oversaturation penalty
    a = _make_project(db_session, sample_user_id, "Today's Sat", days_ago(1), days_ago(30))
    _add_fresh_door(db_session, a.id, days_ago(1))
    # started_at within today (UTC): a few hours before `now`
    started_today = (utcnow - timedelta(hours=2)).isoformat()
    db_session.add(
        SessionRow(
            user_id=sample_user_id,
            project_id=a.id,
            started_at=started_today,
            wins_count=0,
        )
    )
    db_session.commit()

    # Project B: no session today
    b = _make_project(db_session, sample_user_id, "Untouched Today", days_ago(1), days_ago(30))
    _add_fresh_door(db_session, b.id, days_ago(1))

    result = pick_project(db_session, sample_user_id, now=utcnow)

    assert result.choice is not None
    assert result.choice["id"] == b.id


def test_returns_none_when_no_project_has_fresh_open_doors(
    db_session, sample_user_id, utcnow, days_ago
):
    a = _make_project(db_session, sample_user_id, "Only Stale", days_ago(1), days_ago(30))
    # A door but it's already stale (surface_count = 5, at threshold).
    stale = NextAction(
        project_id=a.id,
        door="tired door",
        est_minutes=5,
        energy_fit="medium",
        status="open",
        surface_count=5,
        created_at=days_ago(1),
    )
    db_session.add(stale)
    db_session.commit()

    result = pick_project(db_session, sample_user_id, now=utcnow)

    assert result.choice is None
    assert "no active projects with fresh open doors" in result.reason
