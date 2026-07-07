"""door_picker: picks lowest surface_count on tie, returns None when all
stale, and increments surface_count on serve."""

from __future__ import annotations

from api.decision.door_picker import pick_door
from api.models import NextAction, Project


def _make_project(session, user_id: int, created_at: str) -> Project:
    p = Project(
        user_id=user_id,
        title="Test Project",
        why="because",
        status="active",
        last_touched_at=created_at,
        created_at=created_at,
    )
    session.add(p)
    session.commit()
    session.refresh(p)
    return p


def _make_door(
    session,
    project_id: int,
    door: str,
    energy_fit: str,
    surface_count: int,
    created_at: str,
    est_minutes: int = 5,
    status: str = "open",
) -> NextAction:
    a = NextAction(
        project_id=project_id,
        door=door,
        est_minutes=est_minutes,
        energy_fit=energy_fit,
        status=status,
        surface_count=surface_count,
        created_at=created_at,
    )
    session.add(a)
    session.commit()
    session.refresh(a)
    return a


def test_picks_lowest_surface_count_when_tied_on_energy(
    db_session, sample_user_id, days_ago, utcnow
):
    p = _make_project(db_session, sample_user_id, days_ago(1))
    served_more = _make_door(
        db_session, p.id, "door A", "medium", surface_count=3, created_at=days_ago(1)
    )
    served_less = _make_door(
        db_session, p.id, "door B", "medium", surface_count=1, created_at=days_ago(1)
    )

    result = pick_door(db_session, p.id, "medium")

    assert result.choice is not None
    assert result.choice["id"] == served_less.id
    # Losers shouldn't have been incremented.
    db_session.refresh(served_more)
    assert served_more.surface_count == 3


def test_returns_none_when_all_doors_are_stale(
    db_session, sample_user_id, days_ago
):
    p = _make_project(db_session, sample_user_id, days_ago(1))
    # Both doors have surface_count >= 5 (stale threshold).
    _make_door(
        db_session, p.id, "old door 1", "medium", surface_count=5, created_at=days_ago(1)
    )
    _make_door(
        db_session, p.id, "old door 2", "medium", surface_count=7, created_at=days_ago(1)
    )

    result = pick_door(db_session, p.id, "medium")

    assert result.choice is None
    assert "no open doors" in result.reason


def test_increments_surface_count_on_serve(
    db_session, sample_user_id, days_ago
):
    p = _make_project(db_session, sample_user_id, days_ago(1))
    door = _make_door(
        db_session, p.id, "only door", "high", surface_count=2, created_at=days_ago(1)
    )

    result = pick_door(db_session, p.id, "high")

    assert result.choice["id"] == door.id
    db_session.refresh(door)
    assert door.surface_count == 3
