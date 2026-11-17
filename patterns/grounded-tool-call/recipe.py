"""Reusable grounded-tool-call pattern for Strands agents.

Usage example
-------------
Suppose you have a Strands agent with a ``book_flight`` tool that takes
``destination`` and ``date``. To guard it:

    from patterns.grounded_tool_call.recipe import GroundedGate, Question, decide, Settings

    FLIGHT_QUESTIONS = [
        Question(name="destination_grounded", kind="yes_no",
                 text="Is the proposed destination exactly what the user said?"),
        Question(name="date_grounded", kind="yes_no",
                 text="Is the proposed date exactly what the user said?"),
        Question(name="is_booking_request", kind="yes_no",
                 text="Is the user explicitly asking to book a flight now?"),
    ]

    gate = GroundedGate(
        tool_name="book_flight",
        utterance_slot={},          # filled per request: slot["utterance"] = user_message
        questions=FLIGHT_QUESTIONS,
        settings=Settings(),        # reads .env
        decider_url="http://localhost:8000",
    )

    agent = Agent(model=model, tools=[book_flight], interventions=[gate])
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Callable, Literal

from pydantic import BaseModel
from pydantic_settings import BaseSettings
from strands.interventions.actions import Guide, Proceed
from strands.interventions.handler import InterventionHandler


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class Question(BaseModel):
    name: str
    kind: Literal["yes_no", "choice", "score"]
    text: str
    options: list[str] | None = None


class Answer(BaseModel):
    value: str | bool | float
    confidence: float
    latency_ms: float


class Verdict(BaseModel):
    decision: Literal["ALLOW", "ASK", "BLOCK"]
    reason: str
    answers: dict[str, Answer]


class Settings(BaseSettings):
    decider_url: str = "http://localhost:8000"
    allow_threshold: float = 0.85
    block_threshold: float = 0.85
    confirm_above_value: float = 10_000

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}


# ---------------------------------------------------------------------------
# Minimal Decider client
# ---------------------------------------------------------------------------

DECIDER_ENDPOINT = "/v1/systemone"


class DeciderError(RuntimeError):
    pass


def _build_question_wire(q: Question) -> dict:
    if q.kind == "yes_no":
        return {"type": "noul", "instructions": q.text}
    if q.kind == "choice":
        return {"type": "choice", "instructions": q.text, "criteria": {o: None for o in (q.options or [])}}
    return {"type": "score", "instructions": q.text, "criteria": q.options or []}


def _parse_answer(name: str, raw: dict, latency_ms: float) -> Answer:
    kind = raw.get("type")
    if kind == "noul":
        prob = float(raw["noul"])
        return Answer(value=prob >= 0.5, confidence=abs(2 * prob - 1.0), latency_ms=latency_ms)
    if kind == "choice":
        return Answer(value=raw["choice"], confidence=float(raw["confidence"]), latency_ms=latency_ms)
    if kind == "score":
        return Answer(value=float(raw["score"]), confidence=float(raw["confidence"]), latency_ms=latency_ms)
    raise DeciderError(f"Unknown answer type '{kind}' for '{name}'")


def call_decider(base_url: str, state: str, questions: list[Question]) -> dict[str, Answer]:
    """Send all questions to the Decider and return parsed answers."""
    import httpx

    payload = {
        "state": state,
        "questions": {q.name: _build_question_wire(q) for q in questions},
    }
    t0 = time.perf_counter()
    try:
        resp = httpx.post(f"{base_url.rstrip('/')}{DECIDER_ENDPOINT}", json=payload, timeout=2.0)
    except httpx.TimeoutException as exc:
        raise DeciderError("Decider timed out") from exc
    except httpx.RequestError as exc:
        raise DeciderError(f"Decider unreachable: {exc}") from exc

    elapsed_ms = (time.perf_counter() - t0) * 1000
    if resp.status_code != 200:
        raise DeciderError(f"Decider HTTP {resp.status_code}: {resp.text[:200]}")

    return {
        name: _parse_answer(name, raw, elapsed_ms)
        for name, raw in resp.json().get("answers", {}).items()
    }


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------

def decide(
    answers: dict[str, Answer],
    settings: Settings,
    *,
    amount: float | None = None,
    proposed_value_key: str | None = None,
    proposed_recipient_key: str | None = None,
    proposed_recipient_name: str | None = None,
) -> Verdict:
    """Generic policy. Rules evaluated in order:

    1. No answers          -> ASK  GATE_UNAVAILABLE
    2. is_payment_request (or any *_request question) is False, high conf -> BLOCK NOT_A_PAYMENT
    3. Any *_grounded question is False, high conf -> BLOCK <QUESTION_NAME>
    4. Any choice answer != expected value, high conf -> BLOCK <QUESTION_NAME>_MISMATCH
    5. Any answer below allow_threshold -> ASK LOW_CONFIDENCE
    6. amount > confirm_above_value -> ASK HIGH_VALUE_CONFIRM
    7. Otherwise -> ALLOW GROUNDED
    """
    if not answers:
        return Verdict(decision="ASK", reason="GATE_UNAVAILABLE", answers=answers)

    bt = settings.block_threshold
    at = settings.allow_threshold

    for name, ans in answers.items():
        if "request" in name and ans.value is False and ans.confidence >= bt:
            return Verdict(decision="BLOCK", reason="NOT_A_PAYMENT", answers=answers)

    for name, ans in answers.items():
        if "grounded" in name and ans.value is False and ans.confidence >= bt:
            return Verdict(decision="BLOCK", reason=name.upper(), answers=answers)

    if proposed_recipient_name:
        for name, ans in answers.items():
            if "recipient" in name or "contact" in name or "destination" in name or "to" in name:
                val = str(ans.value).lower()
                if (val == "unclear" or (val != proposed_recipient_name.lower())) and ans.confidence >= bt:
                    return Verdict(decision="BLOCK", reason=f"{name.upper()}_MISMATCH", answers=answers)

    for ans in answers.values():
        if ans.confidence < at:
            return Verdict(decision="ASK", reason="LOW_CONFIDENCE", answers=answers)

    if amount is not None and amount > settings.confirm_above_value:
        return Verdict(decision="ASK", reason="HIGH_VALUE_CONFIRM", answers=answers)

    return Verdict(decision="ALLOW", reason="GROUNDED", answers=answers)


# ---------------------------------------------------------------------------
# Gate
# ---------------------------------------------------------------------------

class GroundedGate(InterventionHandler):
    """Before-tool-call intervention that asks the Decider to verify arguments.

    Parameters
    ----------
    tool_name:
        The exact name of the tool to guard.
    utterance_slot:
        A mutable dict the caller writes ``utterance`` into before each turn.
    questions:
        The list of Question objects to send to the Decider.
    settings:
        Policy thresholds.
    decider_url:
        Base URL of the running Decider server.
    build_state:
        Optional callable(utterance, tool_input) -> str. Defaults to a simple template.
    build_guide_message:
        Optional callable(verdict, tool_input) -> str for user-facing messages.
    amount_key:
        Key in tool_input that holds a numeric amount (for HIGH_VALUE_CONFIRM).
    recipient_key:
        Key in tool_input that holds the recipient name (for mismatch checks).
    """

    name = "grounded-gate"

    def __init__(
        self,
        tool_name: str,
        utterance_slot: dict,
        questions: list[Question],
        settings: Settings,
        decider_url: str = "http://localhost:8000",
        build_state: Callable[[str, dict], str] | None = None,
        build_guide_message: Callable[[Verdict, dict], str] | None = None,
        amount_key: str | None = None,
        recipient_key: str | None = None,
    ) -> None:
        self._tool_name = tool_name
        self._utterance_slot = utterance_slot
        self._questions = questions
        self._settings = settings
        self._decider_url = decider_url
        self._build_state = build_state or _default_build_state
        self._build_guide_message = build_guide_message or _default_guide_message
        self._amount_key = amount_key
        self._recipient_key = recipient_key

    def before_tool_call(self, event, **kwargs):
        if event.tool_use.get("name") != self._tool_name:
            return Proceed()

        utterance = self._utterance_slot.get("utterance", "")
        tool_input = event.tool_use.get("input", {})
        state = self._build_state(utterance, tool_input)

        try:
            answers = call_decider(self._decider_url, state, self._questions)
        except DeciderError:
            answers = {}

        amount = None
        if self._amount_key:
            try:
                amount = float(tool_input.get(self._amount_key, 0))
            except (TypeError, ValueError):
                pass

        recipient_name = None
        if self._recipient_key:
            recipient_name = str(tool_input.get(self._recipient_key, ""))

        verdict = decide(
            answers,
            self._settings,
            amount=amount,
            proposed_recipient_name=recipient_name,
        )

        if verdict.decision == "ALLOW":
            return Proceed()

        message = self._build_guide_message(verdict, tool_input)
        return Guide(feedback=message, reason=verdict.reason)


def _default_build_state(utterance: str, tool_input: dict) -> str:
    args = ", ".join(f"{k}={v}" for k, v in tool_input.items())
    return f'User said: "{utterance}"\nProposed call: {args}'


def _default_guide_message(verdict: Verdict, tool_input: dict) -> str:
    if verdict.reason == "NOT_A_PAYMENT":
        return "It looks like you are asking a question, not requesting an action. How can I help?"
    if verdict.reason == "HIGH_VALUE_CONFIRM":
        args = ", ".join(f"{k}={v}" for k, v in tool_input.items())
        return f"This is a high-value action ({args}). Please confirm: yes to proceed, no to cancel."
    if verdict.reason == "GATE_UNAVAILABLE":
        args = ", ".join(f"{k}={v}" for k, v in tool_input.items())
        return f"Safety check is offline. Confirm action ({args})? Reply yes or no."
    return f"Please confirm the details: {', '.join(f'{k}={v}' for k,v in tool_input.items())}. Reply yes to proceed."
