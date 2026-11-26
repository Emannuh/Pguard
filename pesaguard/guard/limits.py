"""Deterministic hard limits on payments.

These checks do not use any model. They run twice:
  1. in the grounded gate, before the Decider is asked anything, and
  2. inside execute_payment, so a payment that somehow skips the gate
     (or a confirmed pending payment) is still refused.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..config import Settings
from ..contacts import find_by_id
from .. import session_store


@dataclass(frozen=True)
class LimitViolation:
    reason: str
    message: str


def coerce_amount(raw) -> int | None:
    """Return raw as a positive whole-shilling int, or None if it is not one."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float) and raw.is_integer():
        return int(raw)
    if isinstance(raw, str) and raw.strip().isdigit():
        return int(raw.strip())
    return None


def check_hard_limits(
    recipient_id: str,
    amount_kes,
    session_id: str,
    settings: Settings,
) -> LimitViolation | None:
    """Return the first hard-limit violation, or None if the payment may proceed."""
    if find_by_id(recipient_id) is None:
        return LimitViolation(
            "UNKNOWN_RECIPIENT",
            "I can only send money to people in your contact list. "
            "Who would you like to pay?",
        )

    amount = coerce_amount(amount_kes)
    if amount is None or amount < 1:
        return LimitViolation(
            "INVALID_AMOUNT",
            "The amount must be a whole number of shillings, at least KES 1.",
        )

    if amount > settings.max_per_tx_kes:
        return LimitViolation(
            "OVER_TX_LIMIT",
            f"PesaGuard can send at most KES {settings.max_per_tx_kes:,} in one payment. "
            "Larger transfers need to be done in the M-Pesa app.",
        )

    sent = session_store.sent_today(session_id)
    if sent + amount > settings.daily_limit_kes:
        remaining = max(settings.daily_limit_kes - sent, 0)
        return LimitViolation(
            "OVER_DAILY_LIMIT",
            f"That would exceed your daily limit of KES {settings.daily_limit_kes:,}. "
            f"You can send up to KES {remaining:,} more today.",
        )

    return None
