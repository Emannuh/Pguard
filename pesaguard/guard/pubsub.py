"""In-memory pub/sub for DecisionEvents, keyed by session_id."""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque

from .models import DecisionEvent

_subscribers: dict[str, list[asyncio.Queue[DecisionEvent]]] = defaultdict(list)
_recent: dict[str, deque[dict]] = defaultdict(lambda: deque(maxlen=50))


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
    """Record the event and put it on every queue subscribed to its session."""
    _recent[event.session_id].append({
        "decision": event.decision,
        "reason": event.reason,
        "recipient_id": event.proposed_call.recipient_id,
        "amount_kes": event.proposed_call.amount_kes,
        "gate_ms": round(event.gate_ms, 1),
    })
    for q in list(_subscribers.get(event.session_id, [])):
        q.put_nowait(event)


def recent(session_id: str) -> list[dict]:
    """Decisions recorded for a session, oldest first (last 50)."""
    return list(_recent.get(session_id, ()))
