"""In-memory pub/sub for DecisionEvents, keyed by session_id."""

from __future__ import annotations

import asyncio
from collections import defaultdict

from .models import DecisionEvent

_subscribers: dict[str, list[asyncio.Queue[DecisionEvent]]] = defaultdict(list)


def subscribe(session_id: str) -> asyncio.Queue[DecisionEvent]:
    """Create and register a new queue for a session."""
    q: asyncio.Queue[DecisionEvent] = asyncio.Queue()
    _subscribers[session_id].append(q)
    return q


def unsubscribe(session_id: str, q: asyncio.Queue[DecisionEvent]) -> None:
    """Remove a queue from a session's subscriber list."""
    subs = _subscribers.get(session_id, [])
    if q in subs:
        subs.remove(q)


def publish(event: DecisionEvent) -> None:
    """Put an event on every queue subscribed to its session."""
    for q in list(_subscribers.get(event.session_id, [])):
        q.put_nowait(event)
