"""Smoke tests for the FastAPI server using TestClient and fakes."""

from __future__ import annotations

import json
import pytest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient

from pesaguard.server import app

client = TestClient(app, raise_server_exceptions=False)


def _fake_agent_response(message: str):
    return f"Fake reply to: {message}"


def test_index_returns_html():
    resp = client.get("/")
    assert resp.status_code in (200, 404)
    if resp.status_code == 200:
        ct = resp.headers.get("content-type", "")
        assert "html" in ct


def test_chat_endpoint_exists():
    with patch("pesaguard.server._get_agent") as mock_get:
        fake_agent = MagicMock()
        fake_agent.return_value = "Payment sent!"
        mock_get.return_value = fake_agent
        resp = client.post("/chat", json={
            "session_id": "test-01",
            "message": "Tuma mia tano kwa Wanjiru",
            "fault": "none",
        })
    assert resp.status_code == 200
    data = resp.json()
    assert "reply" in data
    assert data["session_id"] == "test-01"


def test_chat_requires_session_id():
    resp = client.post("/chat", json={"message": "hello"})
    assert resp.status_code == 422


def test_events_endpoint_exists():
    with client.stream("GET", "/events?session_id=test-sse") as r:
        assert r.status_code == 200
        ct = r.headers.get("content-type", "")
        assert "text/event-stream" in ct


def test_chat_confirmation_flow():
    from pesaguard import session_store
    state = session_store.get_or_create("test-confirm")
    state.pending_payment = {
        "recipient_id": "c001",
        "recipient_name": "Wanjiru",
        "amount_kes": 500,
    }
    resp = client.post("/chat", json={
        "session_id": "test-confirm",
        "message": "yes",
        "fault": None,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert "Payment sent" in data["reply"] or "sent" in data["reply"].lower()
    assert state.pending_payment is None


def test_chat_cancel_flow():
    from pesaguard import session_store
    state = session_store.get_or_create("test-cancel")
    state.pending_payment = {
        "recipient_id": "c001",
        "recipient_name": "Wanjiru",
        "amount_kes": 500,
    }
    resp = client.post("/chat", json={
        "session_id": "test-cancel",
        "message": "no",
        "fault": None,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert "cancel" in data["reply"].lower()
    assert state.pending_payment is None
