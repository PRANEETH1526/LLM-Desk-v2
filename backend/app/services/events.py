"""Per-session event bus backing SSE streaming with reconnect.

Every streamed event is (a) persisted to ``session_events`` with a monotonic
per-session ``seq`` and (b) fanned out to any live subscribers. Because events
are persisted, a mobile client that drops and reconnects with ``Last-Event-ID``
can replay exactly what it missed and then continue live — and the agent task
that produces the events runs independently of any subscriber, so a dropped
connection never kills it.

Single-process design (matches the deployment scope): an in-memory fan-out plus
the durable DB log. Horizontal scale-out would swap the fan-out for Redis
pub/sub, but the DB replay contract stays the same.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from app.db.base import SessionLocal
from app.db.models import SessionEvent


@dataclass
class Event:
    seq: int
    type: str
    data: dict[str, Any]

    def sse(self) -> str:
        import json

        return (
            f"id: {self.seq}\n"
            f"event: {self.type}\n"
            f"data: {json.dumps(self.data)}\n\n"
        )


# Sentinel pushed to subscriber queues to signal the stream is complete.
_DONE = object()


class EventBus:
    def __init__(self):
        self._subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._seq: dict[str, int] = {}

    async def _next_seq(self, session_id: str) -> int:
        if session_id not in self._seq:
            async with SessionLocal() as db:
                current = await db.scalar(
                    select(SessionEvent.seq)
                    .where(SessionEvent.session_id == session_id)
                    .order_by(SessionEvent.seq.desc())
                    .limit(1)
                )
            self._seq[session_id] = int(current or 0)
        self._seq[session_id] += 1
        return self._seq[session_id]

    async def publish(self, session_id: str, event_type: str, data: dict) -> Event:
        async with self._locks[session_id]:
            seq = await self._next_seq(session_id)
            async with SessionLocal() as db:
                db.add(
                    SessionEvent(
                        session_id=session_id, seq=seq, event_type=event_type, data=data
                    )
                )
                await db.commit()
            event = Event(seq=seq, type=event_type, data=data)
            for q in list(self._subscribers.get(session_id, ())):
                q.put_nowait(event)
            return event

    async def close_stream(self, session_id: str) -> None:
        """Signal all current subscribers that the logical stream is done."""
        for q in list(self._subscribers.get(session_id, ())):
            q.put_nowait(_DONE)

    def subscribe(self, session_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subscribers[session_id].add(q)
        return q

    def unsubscribe(self, session_id: str, q: asyncio.Queue) -> None:
        self._subscribers.get(session_id, set()).discard(q)

    async def replay_since(self, session_id: str, last_seq: int) -> list[Event]:
        async with SessionLocal() as db:
            rows = await db.scalars(
                select(SessionEvent)
                .where(
                    SessionEvent.session_id == session_id,
                    SessionEvent.seq > last_seq,
                )
                .order_by(SessionEvent.seq)
            )
            return [Event(seq=r.seq, type=r.event_type, data=r.data or {}) for r in rows]


# Process-wide singleton.
bus = EventBus()
DONE = _DONE
