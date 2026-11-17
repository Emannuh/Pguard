"""Grounded gate: intervention handler that guards send_money tool calls."""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone

from strands.interventions.actions import Guide, Proceed
from strands.interventions.handler import InterventionHandler

from ..config import get_settings
from ..contacts import CONTACTS, find_by_name
from .decider_client import DeciderClient, DeciderError
from .models import DecisionEvent, ProposedCall
from .policy import decide
from .pubsub import publish
from .questions import build_questions, build_state

_AMOUNT_RE = re.compile(r"\b(\d[\d,]*)\b")


def _extract_said_amount(utterance: str) -> int | None:
    """Best-effort extraction of a numeric amount from the utterance."""
    swahili_map = {
        "mia moja": 100,
        "mia mbili": 200,
        "mia tano": 500,
        "elfu moja": 1000,
        "thao": 1000,
        "elfu mbili": 2000,
        "2 thao": 2000,
        "elfu tano": 5000,
    }
    lower = utterance.lower()
    for phrase, val in swahili_map.items():
        if phrase in lower:
            return val
    matches = _AMOUNT_RE.findall(utterance)
    if matches:
        try:
            return int(matches[0].replace(",", ""))
        except ValueError:
            return None
    return None


def _reason_to_message(
    reason: str,
    proposed_call: ProposedCall,
    utterance: str,
    answers: dict,
) -> str:
    """Convert a policy reason code into a user-facing clarifying question."""
    if reason == "AMOUNT_NOT_GROUNDED":
        said = _extract_said_amount(utterance)
        if said and said != proposed_call.amount_kes:
            return (
                f"Did you mean KES {said:,} or KES {proposed_call.amount_kes:,}? "
                "Please confirm the exact amount."
            )
        return f"Please confirm: did you want to send KES {proposed_call.amount_kes:,}?"

    if reason == "RECIPIENT_MISMATCH":
        recipient_ans = answers.get("recipient")
        if recipient_ans:
            decider_pick = str(recipient_ans.value)
            if decider_pick.lower() not in ("unclear",):
                return (
                    f"Did you mean {decider_pick} or {proposed_call.recipient_name}? "
                    "Please clarify who you want to pay."
                )
        return "Who exactly do you want to send money to? Please name the contact."

    if reason == "NOT_A_PAYMENT":
        return (
            "It looks like you are asking a question rather than sending money. "
            "How can I help you?"
        )

    if reason in ("LOW_CONFIDENCE", "HIGH_VALUE_CONFIRM"):
        return (
            f"To confirm: send KES {proposed_call.amount_kes:,} to "
            f"{proposed_call.recipient_name}? Reply 'yes' to proceed or 'no' to cancel."
        )

    # GATE_UNAVAILABLE
    return (
        f"The safety check is temporarily offline. "
        f"Send KES {proposed_call.amount_kes:,} to {proposed_call.recipient_name}? "
        "Reply 'yes' to proceed or 'no' to cancel."
    )


class GroundedGate(InterventionHandler):
    """Before send_money runs, check that the arguments are grounded in the utterance."""

    name = "grounded-gate"

    def __init__(self, session_id: str, utterance_slot: dict) -> None:
        self._session_id = session_id
        self._utterance_slot = utterance_slot

    def before_tool_call(self, event, **kwargs):
        tool_name = event.tool_use.get("name", "")
        if tool_name != "send_money":
            return Proceed()

        cfg = get_settings()
        utterance: str = self._utterance_slot.get("utterance", "")

        inp = event.tool_use.get("input", {})
        recipient_id: str = inp.get("recipient_id", "")
        amount_kes: int = inp.get("amount_kes", 0)

        contact = find_by_name(recipient_id) or next(
            (c for c in CONTACTS if c.id == recipient_id), None
        )
        recipient_name = contact.name if contact else recipient_id

        proposed = ProposedCall(
            recipient_id=recipient_id,
            recipient_name=recipient_name,
            amount_kes=amount_kes,
        )

        questions = build_questions(proposed, CONTACTS)
        state = build_state(utterance, CONTACTS, proposed)

        gate_start = time.perf_counter()
        try:
            decider = DeciderClient(cfg.decider_url)
            answers = decider.ask(state, questions)
        except DeciderError:
            answers = {}

        gate_ms = (time.perf_counter() - gate_start) * 1000
        verdict = decide(answers, proposed, cfg)

        event_obj = DecisionEvent(
            session_id=self._session_id,
            utterance=utterance,
            proposed_call=proposed,
            answers=answers,
            decision=verdict.decision,
            reason=verdict.reason,
            gate_ms=gate_ms,
            timestamp=datetime.now(timezone.utc),
        )
        publish(event_obj)

        if verdict.decision == "ALLOW":
            return Proceed()

        message = _reason_to_message(verdict.reason, proposed, utterance, answers)
        return Guide(feedback=message, reason=verdict.reason)
