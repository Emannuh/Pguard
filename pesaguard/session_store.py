"""Per-session state: conversation history and pending payment slot."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any


@dataclass
class SessionState:
    utterance_slot: dict[str, Any] = field(default_factory=dict)
    pending_payment: dict[str, Any] | None = None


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
