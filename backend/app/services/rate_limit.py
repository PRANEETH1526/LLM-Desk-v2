"""Per-user rate limiting for expensive actions (session / sandbox creation).

A simple durable sliding-window counter backed by the ``rate_events`` table:
count a user's events for an action in the last hour and reject if over the
configured limit. Durable (survives restarts) and correct for the single-process
deployment scope; a Redis token bucket would be the scale-out swap.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.db.models import RateEvent


class RateLimitExceeded(Exception):
    def __init__(self, action: str, limit: int):
        self.action = action
        self.limit = limit
        super().__init__(f"Rate limit exceeded for {action}: {limit}/hour")


async def check_and_record(db, user_id: str, action: str, limit_per_hour: int) -> None:
    window_start = datetime.now(timezone.utc) - timedelta(hours=1)
    count = await db.scalar(
        select(func.count())
        .select_from(RateEvent)
        .where(
            RateEvent.user_id == user_id,
            RateEvent.action == action,
            RateEvent.created_at >= window_start,
        )
    )
    if (count or 0) >= limit_per_hour:
        raise RateLimitExceeded(action, limit_per_hour)
    db.add(RateEvent(user_id=user_id, action=action))
    await db.commit()
