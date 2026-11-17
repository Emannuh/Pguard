"""Unit tests for the grounded gate using fake Decider responses."""

from __future__ import annotations

import pytest

from pesaguard.config import Settings
from pesaguard.guard.models import Answer, ProposedCall, Verdict
from pesaguard.guard.policy import decide


BASE_SETTINGS = Settings(
    _env_file=None,
    allow_threshold=0.85,
    block_threshold=0.85,
    confirm_above_kes=10_000,
    payment_mode="mock",
)


def _make_answers(
    is_payment: bool = True,
    is_payment_conf: float = 0.95,
    amount_ok: bool = True,
    amount_conf: float = 0.95,
    recipient: str = "Wanjiru",
    recipient_conf: float = 0.95,
) -> dict[str, Answer]:
    return {
        "is_payment_request": Answer(value=is_payment, confidence=is_payment_conf, latency_ms=10),
        "amount_grounded": Answer(value=amount_ok, confidence=amount_conf, latency_ms=10),
        "recipient": Answer(value=recipient, confidence=recipient_conf, latency_ms=10),
    }


WANJIRU = ProposedCall(recipient_id="c001", recipient_name="Wanjiru", amount_kes=500)


def test_allow_all_pass():
    answers = _make_answers()
    v = decide(answers, WANJIRU, BASE_SETTINGS)
    assert v.decision == "ALLOW"
    assert v.reason == "GROUNDED"


def test_block_amount_not_grounded():
    answers = _make_answers(amount_ok=False, amount_conf=0.9)
    v = decide(answers, WANJIRU, BASE_SETTINGS)
    assert v.decision == "BLOCK"
    assert v.reason == "AMOUNT_NOT_GROUNDED"


def test_block_recipient_mismatch():
    answers = _make_answers(recipient="Wanjiku", recipient_conf=0.9)
    v = decide(answers, WANJIRU, BASE_SETTINGS)
    assert v.decision == "BLOCK"
    assert v.reason == "RECIPIENT_MISMATCH"


def test_block_not_a_payment():
    answers = _make_answers(is_payment=False, is_payment_conf=0.95)
    v = decide(answers, WANJIRU, BASE_SETTINGS)
    assert v.decision == "BLOCK"
    assert v.reason == "NOT_A_PAYMENT"


def test_ask_high_value():
    answers = _make_answers(recipient="Otieno")
    big = ProposedCall(recipient_id="c006", recipient_name="Otieno", amount_kes=15_000)
    v = decide(answers, big, BASE_SETTINGS)
    assert v.decision == "ASK"
    assert v.reason == "HIGH_VALUE_CONFIRM"


def test_ask_low_confidence():
    answers = _make_answers(amount_conf=0.6)
    v = decide(answers, WANJIRU, BASE_SETTINGS)
    assert v.decision == "ASK"
    assert v.reason == "LOW_CONFIDENCE"


def test_gate_unavailable_empty_answers():
    v = decide({}, WANJIRU, BASE_SETTINGS)
    assert v.decision == "ASK"
    assert v.reason == "GATE_UNAVAILABLE"


def test_reason_messages():
    from pesaguard.guard.grounded_gate import _reason_to_message

    answers = _make_answers(recipient="Wanjiku")
    msg = _reason_to_message("RECIPIENT_MISMATCH", WANJIRU, "Pay Wanjiku", answers)
    assert "Wanjiku" in msg or "Wanjiru" in msg

    msg2 = _reason_to_message("AMOUNT_NOT_GROUNDED", WANJIRU, "Tuma mia tano kwa Wanjiru", {})
    assert "500" in msg2 or "confirm" in msg2.lower()

    msg3 = _reason_to_message("HIGH_VALUE_CONFIRM", WANJIRU, "Send 500 to Wanjiru", {})
    assert "yes" in msg3.lower()

    msg4 = _reason_to_message("GATE_UNAVAILABLE", WANJIRU, "", {})
    assert "safety check" in msg4.lower()
