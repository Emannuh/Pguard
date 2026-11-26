"""Pure decision function: takes Decider answers and returns a Verdict."""

from .models import Answer, ProposedCall, Verdict
from ..config import Settings


def decide(
    answers: dict[str, Answer],
    proposed_call: ProposedCall,
    settings: Settings,
    sent_today_kes: int = 0,
) -> Verdict:
    """Apply policy rules in order and return the first matching Verdict."""

    # Rule 1: no answers at all
    if not answers:
        return Verdict(
            decision="ASK",
            reason="GATE_UNAVAILABLE",
            answers=answers,
        )

    is_payment = answers.get("is_payment_request")
    amount_ok = answers.get("amount_grounded")
    recipient_ans = answers.get("recipient")

    # Rule 2: not a payment request
    if (
        is_payment is not None
        and is_payment.value is False
        and is_payment.confidence >= settings.block_threshold
    ):
        return Verdict(decision="BLOCK", reason="NOT_A_PAYMENT", answers=answers)

    # Rule 3: amount not grounded
    if (
        amount_ok is not None
        and amount_ok.value is False
        and amount_ok.confidence >= settings.block_threshold
    ):
        return Verdict(decision="BLOCK", reason="AMOUNT_NOT_GROUNDED", answers=answers)

    # Rule 4: recipient mismatch or unclear
    if recipient_ans is not None and recipient_ans.confidence >= settings.block_threshold:
        chosen = str(recipient_ans.value).lower()
        if chosen == "unclear" or chosen != proposed_call.recipient_name.lower():
            return Verdict(decision="BLOCK", reason="RECIPIENT_MISMATCH", answers=answers)

    # Rule 5: any answer below allow threshold
    for ans in answers.values():
        if ans.confidence < settings.allow_threshold:
            return Verdict(decision="ASK", reason="LOW_CONFIDENCE", answers=answers)

    # Rule 6: high value payment, counting what was already sent today so that
    # splitting a large transfer into small ones still needs confirmation
    if proposed_call.amount_kes + sent_today_kes > settings.confirm_above_kes:
        return Verdict(decision="ASK", reason="HIGH_VALUE_CONFIRM", answers=answers)

    # Rule 7: all pass
    return Verdict(decision="ALLOW", reason="GROUNDED", answers=answers)
