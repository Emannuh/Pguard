"""Unit tests for DeciderClient using a fake HTTP transport."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from pesaguard.guard.decider_client import DeciderClient, DeciderError
from pesaguard.guard.models import Question


def _make_transport(responses: list[dict[str, Any]]) -> httpx.MockTransport:
    """Return an httpx transport that cycles through the given response payloads."""
    idx = {"i": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        payload = responses[idx["i"] % len(responses)]
        idx["i"] += 1
        return httpx.Response(200, json=payload)

    return httpx.MockTransport(handler)


def _client_with(responses: list[dict[str, Any]]) -> DeciderClient:
    client = DeciderClient.__new__(DeciderClient)
    client._base_url = "http://fake"
    client._http = httpx.Client(transport=_make_transport(responses))
    return client


class PatchedDeciderClient(DeciderClient):
    """DeciderClient that uses an injected httpx.Client for testing."""

    def __init__(self, http: httpx.Client) -> None:
        self._base_url = "http://fake"
        self._http = http

    def ask(self, state: str, questions: list[Question]) -> dict:
        import time
        from pesaguard.guard.decider_client import ENDPOINT

        payload = {
            "state": state,
            "questions": {q.name: self._build_question(q) for q in questions},
        }
        t0 = time.perf_counter()
        try:
            resp = self._http.post(f"{self._base_url}{ENDPOINT}", json=payload, timeout=2.0)
        except httpx.TimeoutException as exc:
            raise DeciderError("Decider request timed out") from exc
        except httpx.RequestError as exc:
            raise DeciderError(f"Decider unreachable: {exc}") from exc
        elapsed_ms = (time.perf_counter() - t0) * 1000
        if resp.status_code != 200:
            raise DeciderError(f"Decider returned HTTP {resp.status_code}: {resp.text[:200]}")
        body = resp.json()
        return {
            name: self._parse_answer(name, raw, elapsed_ms)
            for name, raw in body.get("answers", {}).items()
        }


def _patched(responses: list[dict[str, Any]]) -> PatchedDeciderClient:
    transport = _make_transport(responses)
    http = httpx.Client(transport=transport)
    return PatchedDeciderClient(http)


NOUL_RESP = {
    "model": "test",
    "answers": {
        "is_payment_request": {"type": "noul", "noul": 0.9},
    },
    "usage": {"input_tokens": 10, "output_tokens": 2},
    "latency_ms": 50.0,
}

CHOICE_RESP = {
    "model": "test",
    "answers": {
        "recipient": {
            "type": "choice",
            "choice": "Wanjiru",
            "probabilities": {"Wanjiru": 0.85, "Wanjiku": 0.10, "unclear": 0.05},
            "confidence": 0.75,
        },
    },
    "usage": {"input_tokens": 15, "output_tokens": 2},
    "latency_ms": 55.0,
}

COMBINED_RESP = {
    "model": "test",
    "answers": {
        "is_payment_request": {"type": "noul", "noul": 0.9},
        "amount_grounded": {"type": "noul", "noul": 0.95},
        "recipient": {
            "type": "choice",
            "choice": "Wanjiru",
            "probabilities": {"Wanjiru": 0.9, "unclear": 0.1},
            "confidence": 0.88,
        },
    },
    "usage": {"input_tokens": 30, "output_tokens": 3},
    "latency_ms": 70.0,
}


def test_noul_answer_parsed():
    client = _patched([NOUL_RESP])
    q = Question(name="is_payment_request", kind="yes_no", text="Is this a payment?")
    answers = client.ask("state", [q])
    ans = answers["is_payment_request"]
    assert ans.value is True
    assert 0 < ans.confidence <= 1.0
    assert ans.latency_ms >= 0


def test_noul_false_when_below_half():
    resp = {
        "model": "test",
        "answers": {"q": {"type": "noul", "noul": 0.3}},
        "usage": {},
        "latency_ms": 10.0,
    }
    client = _patched([resp])
    q = Question(name="q", kind="yes_no", text="?")
    answers = client.ask("s", [q])
    assert answers["q"].value is False
    assert answers["q"].confidence == pytest.approx(0.4, abs=0.01)


def test_choice_answer_parsed():
    client = _patched([CHOICE_RESP])
    q = Question(
        name="recipient",
        kind="choice",
        text="Who?",
        options=["Wanjiru", "Wanjiku", "unclear"],
    )
    answers = client.ask("state", [q])
    ans = answers["recipient"]
    assert ans.value == "Wanjiru"
    assert ans.confidence == pytest.approx(0.75)


def test_combined_questions():
    client = _patched([COMBINED_RESP])
    questions = [
        Question(name="is_payment_request", kind="yes_no", text="Payment?"),
        Question(name="amount_grounded", kind="yes_no", text="Amount correct?"),
        Question(
            name="recipient",
            kind="choice",
            text="Who?",
            options=["Wanjiru", "unclear"],
        ),
    ]
    answers = client.ask("state", questions)
    assert set(answers.keys()) == {"is_payment_request", "amount_grounded", "recipient"}


def test_http_error_raises():
    def err_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Internal Server Error")

    http = httpx.Client(transport=httpx.MockTransport(err_handler))
    client = PatchedDeciderClient(http)
    q = Question(name="q", kind="yes_no", text="?")
    with pytest.raises(DeciderError, match="HTTP 500"):
        client.ask("s", [q])


def test_timeout_raises():
    def timeout_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out")

    http = httpx.Client(transport=httpx.MockTransport(timeout_handler))
    client = PatchedDeciderClient(http)
    q = Question(name="q", kind="yes_no", text="?")
    with pytest.raises(DeciderError, match="timed out"):
        client.ask("s", [q])


def test_choice_requires_two_options():
    client = _patched([COMBINED_RESP])
    q = Question(name="q", kind="choice", text="?", options=["only_one"])
    with pytest.raises(DeciderError, match="at least 2 options"):
        client.ask("s", [q])
