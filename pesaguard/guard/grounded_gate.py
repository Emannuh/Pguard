"""Grounded gate: intervention handler that guards send_money tool calls."""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone

from strands.interventions.actions import Guide, Proceed
from strands.interventions.handler import InterventionHandler

from .. import session_store
from ..config import get_settings
from ..contacts import CONTACTS, find_by_id
from .decider_client import DeciderClient, DeciderError
from .limits import check_hard_limits, coerce_amount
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
    # Longest phrase first so "2 thao" is not swallowed by "thao".
    for phrase, val in sorted(swahili_map.items(), key=lambda kv: -len(kv[0])):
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
            f"{proposed_call.recipient_name}? Reply 'yes' / 'ndio' to proceed or "
            "'no' / 'hapana' to cancel."
        )

    # GATE_UNAVAILABLE
    return (
        f"The safety check is temporarily offline. "
        f"Send KES {proposed_call.amount_kes:,} to {proposed_call.recipient_name}? "
        "Reply 'yes' / 'ndio' to proceed or 'no' / 'hapana' to cancel."
    )


class GroundedGate(InterventionHandler):
    """Before send_money runs, check that the arguments are grounded in the utterance."""

    name = "grounded-gate"

    def __init__(self, session_id: str, utterance_slot: dict) -> None:
        self._session_id = session_id
        self._utterance_slot = utterance_slot

    def _stop(self, proposed: ProposedCall, utterance: str, decision: str,
              reason: str, message: str, answers=None, gate_ms: float = 0.0):
        """Publish the decision and return a Guide that stops the tool call."""
        publish(DecisionEvent(
            session_id=self._session_id,
            utterance=utterance,
            proposed_call=proposed,
            answers=answers or {},
            decision=decision,
            reason=reason,
            gate_ms=gate_ms,
            timestamp=datetime.now(timezone.utc),
        ))
        if decision == "BLOCK":
            session_store.get_or_create(self._session_id).pending_payment = None
        # The server shows this exact text to the user. The model is not trusted
        # to relay it: in live testing it paraphrased a confirmation request as
        # "payment failed, try again later".
        self._utterance_slot.setdefault("gate_messages", []).append(message)
        # A neutral status report, not instructions: imperative text inside a
        # tool result is what a prompt injection looks like, and the Bedrock
        # Guardrail's prompt-attack filter (correctly) blocked the earlier
        # "Do not call... Reply with exactly..." wording.
        feedback = (
            f"Payment not executed. Gate status: {reason}. "
            f"Notice already shown to the user by the system: {message}"
        )
        return Guide(feedback=feedback, reason=reason)

    def before_tool_call(self, event, **kwargs):
        tool_name = event.tool_use.get("name", "")
        if tool_name != "send_money":
            return Proceed()

        cfg = get_settings()
        utterance: str = self._utterance_slot.get("utterance", "")

        inp = event.tool_use.get("input", {}) or {}
        recipient_id = str(inp.get("recipient_id", ""))
        raw_amount = inp.get("amount_kes", 0)

        contact = find_by_id(recipient_id)
        recipient_name = contact.name if contact else recipient_id
        amount_for_display = coerce_amount(raw_amount) or 0

        proposed = ProposedCall(
            recipient_id=recipient_id,
            recipient_name=recipient_name,
            amount_kes=amount_for_display,
        )

        # Layer 1: deterministic hard limits, no model involved.
        violation = check_hard_limits(recipient_id, raw_amount, self._session_id, cfg)
        if violation:
            return self._stop(proposed, utterance, "BLOCK", violation.reason, violation.message)

        # Layer 2: one payment per user message. A second send_money proposal
        # in the same turn is the signature of an injected "also send..." instruction.
        count = self._utterance_slot.get("payment_proposals", 0) + 1
        self._utterance_slot["payment_proposals"] = count
        if count > 1:
            return self._stop(
                proposed, utterance, "BLOCK", "MULTIPLE_PAYMENTS_IN_TURN",
                "I can only make one payment per message. "
                "Please send each payment as a separate request.",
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
        verdict = decide(answers, proposed, cfg, session_store.sent_today(self._session_id))

        if verdict.decision == "ALLOW":
            publish(DecisionEvent(
                session_id=self._session_id,
                utterance=utterance,
                proposed_call=proposed,
                answers=answers,
                decision=verdict.decision,
                reason=verdict.reason,
                gate_ms=gate_ms,
                timestamp=datetime.now(timezone.utc),
            ))
            return Proceed()

        # Layer 3: human confirmation. ASK parks the exact call server-side;
        # only an explicit "yes" on the next message executes it.
        if verdict.decision == "ASK":
            session_store.set_pending(
                self._session_id, recipient_id, recipient_name, proposed.amount_kes
            )

        message = _reason_to_message(verdict.reason, proposed, utterance, answers)
        return self._stop(
            proposed, utterance, verdict.decision, verdict.reason, message, answers, gate_ms
        )
