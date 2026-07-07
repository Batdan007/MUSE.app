"""Layer 4: the send gate.

The last-mile veto. Even if we picked a perfect door with a perfect
phrasing, we don't nudge during quiet hours, during an active session,
past our per-hour rate limit, right after another nudge, or if the user
has ignored the last three in a row. Returns a `Decision` with
`choice=True` when clear to nudge, `choice=False` otherwise.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from api.decision.types import Decision
from api.models import Nudge, Session as SessionRow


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


def should_send(
    db_session: Session,
    user_id: int,
    now: Optional[datetime] = None,
    tz: str = "America/Chicago",
) -> Decision:
    """Should we nudge `user_id` right now?

    Blocks (in order):
        1. Local hour in [22, 24) or [0, 8)          -> quiet hours
        2. Active session started in last 30 min      -> user is working
        3. >=3 nudges sent in the last 1 hr           -> rate limit
        4. Last nudge sent < 20 min ago               -> too soon
        5. Last 3 nudges all ignored AND < 4h since   -> 4h backoff
        else                                          -> clear to nudge
    """
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    # 1. Quiet hours in user-local timezone.
    try:
        local = now.astimezone(ZoneInfo(tz))
    except Exception:
        # If the timezone name is bogus, don't block on it -- fall through
        # to UTC-hour check.
        local = now
    local_hour = local.hour
    if local_hour >= 22 or local_hour < 8:
        return Decision(
            choice=False,
            reason="quiet hours (22:00–08:00 local)",
            score_debug={"local_hour": local_hour, "tz": tz},
        )

    # 2. Active session in the last 30 min?
    thirty_ago = (now - timedelta(minutes=30)).isoformat()
    active = db_session.execute(
        select(func.count(SessionRow.id)).where(
            SessionRow.user_id == user_id,
            SessionRow.ended_at.is_(None),
            SessionRow.started_at > thirty_ago,
        )
    ).scalar() or 0
    if active > 0:
        return Decision(
            choice=False,
            reason="user is in an active session",
            score_debug={"active_sessions_last_30m": active},
        )

    # 3. Rate limit: >=3 nudges in the last hour.
    hour_ago = (now - timedelta(hours=1)).isoformat()
    recent_count = db_session.execute(
        select(func.count(Nudge.id)).where(
            Nudge.user_id == user_id,
            Nudge.sent_at > hour_ago,
        )
    ).scalar() or 0
    if recent_count >= 3:
        return Decision(
            choice=False,
            reason="rate limit exceeded (>=3 nudges in the last hour)",
            score_debug={"nudges_last_hour": recent_count},
        )

    # 4. Too soon since last nudge?
    last_nudge = db_session.execute(
        select(Nudge)
        .where(Nudge.user_id == user_id)
        .order_by(desc(Nudge.sent_at))
        .limit(1)
    ).scalar_one_or_none()
    if last_nudge is not None:
        last_sent = _parse_iso(last_nudge.sent_at)
        if last_sent is not None and (now - last_sent) < timedelta(minutes=20):
            return Decision(
                choice=False,
                reason="too soon since last nudge (<20 min)",
                score_debug={
                    "last_sent": last_nudge.sent_at,
                    "since_seconds": (now - last_sent).total_seconds(),
                },
            )

    # 5. Backoff if last 3 nudges were all ignored (explicit ignore, or
    #    outcome window elapsed with no response) and <4h since the most
    #    recent of those.
    last_three = list(
        db_session.execute(
            select(Nudge)
            .where(Nudge.user_id == user_id)
            .order_by(desc(Nudge.sent_at))
            .limit(3)
        ).scalars()
    )
    if len(last_three) == 3:
        all_ignored = True
        for n in last_three:
            if n.response == "ignored":
                continue
            if n.response is None:
                window_ends = _parse_iso(n.outcome_window_ends_at)
                if window_ends is not None and window_ends <= now:
                    # window elapsed with no response -> treated as ignored
                    continue
                all_ignored = False
                break
            # explicit non-ignored response (session_started/snoozed/dismissed)
            all_ignored = False
            break
        if all_ignored:
            newest_ignored = _parse_iso(last_three[0].sent_at)
            if newest_ignored is not None and (now - newest_ignored) < timedelta(hours=4):
                return Decision(
                    choice=False,
                    reason="backing off after 3 ignored nudges",
                    score_debug={
                        "last_ignored_sent_at": last_three[0].sent_at,
                        "since_seconds": (now - newest_ignored).total_seconds(),
                    },
                )

    return Decision(
        choice=True,
        reason="clear to nudge",
        score_debug={
            "local_hour": local_hour,
            "nudges_last_hour": recent_count,
        },
    )
