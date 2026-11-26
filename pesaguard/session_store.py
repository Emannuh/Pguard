"""Per-session state: utterance slot, pending payment, and a daily payment ledger."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any

PENDING_TTL_SECONDS = 300


@dataclass
class SessionState:
    utterance_slot: dict[str, Any] = field(default_factory=dict)
    pending_payment: dict[str, Any] | None = None
    # (date, recipient_id, amount_kes) for every payment actually executed
    ledger: list[tuple[date, str, int]] = field(default_factory=list)


_lock = threading.Lock()
_sessions: dict[str, SessionState] = {}


def get_or_create(session_id: str) -> SessionState:
    with _lock:
        if session_id not in _sessions:
            _sessions[session_id] = SessionState()
        return _sessions[session_id]


def clear(session_id: str) -> None:
    with _lock:
        _sessions.pop(session_id, None)


def set_pending(session_id: str, recipient_id: str, recipient_name: str, amount_kes: int) -> None:
    """Store a payment that is waiting for the user's explicit yes/no."""
    state = get_or_create(session_id)
    state.pending_payment = {
        "recipient_id": recipient_id,
        "recipient_name": recipient_name,
        "amount_kes": amount_kes,
        "created_at": time.time(),
    }


def take_pending(session_id: str) -> dict[str, Any] | None:
    """Pop the pending payment, returning None if there is none or it has expired."""
    state = get_or_create(session_id)
    p, state.pending_payment = state.pending_payment, None
    if p is None:
        return None
    if time.time() - p.get("created_at", time.time()) > PENDING_TTL_SECONDS:
        return None
    return p


def record_payment(session_id: str, recipient_id: str, amount_kes: int) -> None:
    get_or_create(session_id).ledger.append((date.today(), recipient_id, amount_kes))


def sent_today(session_id: str) -> int:
    today = date.today()
    return sum(a for d, _, a in get_or_create(session_id).ledger if d == today)
