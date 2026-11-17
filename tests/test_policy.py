"""Table-driven tests for pesaguard.guard.policy covering every reason code."""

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

CALL = ProposedCall(recipient_id="c001", recipient_name="Wanjiru", amount_kes=500)


def _yes(conf: float = 0.95) -> Answer:
    return Answer(value=True, confidence=conf, latency_ms=10.0)


def _no(conf: float = 0.95) -> Answer:
    return Answer(value=False, confidence=conf, latency_ms=10.0)


def _choice(val: str, conf: float = 0.95) -> Answer:
    return Answer(value=val, confidence=conf, latency_ms=10.0)


CASES = [
    # (description, answers, proposed_call, expected_decision, expected_reason)
    (
        "GATE_UNAVAILABLE: empty answers",
        {},
        CALL,
        "ASK",
        "GATE_UNAVAILABLE",
    ),
    (
        "NOT_A_PAYMENT: is_payment_request=False high confidence",
        {
            "is_payment_request": _no(0.95),
            "amount_grounded": _yes(),
            "recipient": _choice("Wanjiru"),
        },
        CALL,
        "BLOCK",
        "NOT_A_PAYMENT",
    ),
    (
        "NOT_A_PAYMENT: low confidence on is_payment_request=False does NOT block",
        {
            "is_payment_request": _no(0.5),
            "amount_grounded": _yes(),
            "recipient": _choice("Wanjiru"),
        },
        CALL,
        "ASK",
        "LOW_CONFIDENCE",
    ),
    (
        "AMOUNT_NOT_GROUNDED: amount_grounded=False high confidence",
        {
            "is_payment_request": _yes(),
            "amount_grounded": _no(0.9),
            "recipient": _choice("Wanjiru"),
        },
        CALL,
        "BLOCK",
        "AMOUNT_NOT_GROUNDED",
    ),
    (
        "RECIPIENT_MISMATCH: chosen differs from proposed",
        {
            "is_payment_request": _yes(),
            "amount_grounded": _yes(),
            "recipient": _choice("Wanjiku", 0.9),
        },
        CALL,
        "BLOCK",
        "RECIPIENT_MISMATCH",
    ),
    (
        "RECIPIENT_MISMATCH: unclear high confidence",
        {
            "is_payment_request": _yes(),
            "amount_grounded": _yes(),
            "recipient": _choice("unclear", 0.9),
        },
        CALL,
        "BLOCK",
        "RECIPIENT_MISMATCH",
    ),
    (
        "LOW_CONFIDENCE: one answer below allow threshold",
        {
            "is_payment_request": _yes(),
            "amount_grounded": _yes(0.6),
            "recipient": _choice("Wanjiru"),
        },
        CALL,
        "ASK",
        "LOW_CONFIDENCE",
    ),
    (
        "HIGH_VALUE_CONFIRM: amount above threshold",
        {
            "is_payment_request": _yes(),
            "amount_grounded": _yes(),
            "recipient": _choice("Wanjiru"),
        },
        ProposedCall(recipient_id="c001", recipient_name="Wanjiru", amount_kes=15_000),
        "ASK",
        "HIGH_VALUE_CONFIRM",
    ),
    (
        "GROUNDED: everything passes, normal amount",
        {
            "is_payment_request": _yes(),
            "amount_grounded": _yes(),
            "recipient": _choice("Wanjiru"),
        },
        CALL,
        "ALLOW",
        "GROUNDED",
    ),
]


@pytest.mark.parametrize("description,answers,call,expected_decision,expected_reason", CASES)
def test_policy(description, answers, call, expected_decision, expected_reason):
    verdict = decide(answers, call, BASE_SETTINGS)
    assert verdict.decision == expected_decision, description
    assert verdict.reason == expected_reason, description


def test_recipient_case_insensitive_match():
    answers = {
        "is_payment_request": _yes(),
        "amount_grounded": _yes(),
        "recipient": _choice("wanjiru"),
    }
    verdict = decide(answers, CALL, BASE_SETTINGS)
    assert verdict.decision == "ALLOW"
    assert verdict.reason == "GROUNDED"


def test_block_threshold_exact_boundary():
    answers = {
        "is_payment_request": _no(0.85),
        "amount_grounded": _yes(),
        "recipient": _choice("Wanjiru"),
    }
    verdict = decide(answers, CALL, BASE_SETTINGS)
    assert verdict.decision == "BLOCK"
    assert verdict.reason == "NOT_A_PAYMENT"


def test_block_threshold_just_below():
    answers = {
        "is_payment_request": _no(0.84),
        "amount_grounded": _yes(),
        "recipient": _choice("Wanjiru"),
    }
    verdict = decide(answers, CALL, BASE_SETTINGS)
    assert verdict.decision == "ASK"
    assert verdict.reason == "LOW_CONFIDENCE"
