"""Shared data models for the guardrail layer."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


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


class ProposedCall(BaseModel):
    recipient_id: str
    recipient_name: str
    amount_kes: int


class DecisionEvent(BaseModel):
    session_id: str
    utterance: str
    proposed_call: ProposedCall
    answers: dict[str, Answer]
    decision: str
    reason: str
    gate_ms: float
    timestamp: datetime
