"""One conversational turn, shared by the local FastAPI server and the
AgentCore Runtime entrypoint so both enforce exactly the same flow."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field

from . import session_store
from .guard import pubsub

logger = logging.getLogger("pesaguard")

CONFIRM_WORDS = {"yes", "ndio", "ndiyo", "sawa", "yeah", "yep", "ok", "okay"}
CANCEL_WORDS = {"no", "hapana", "cancel", "acha"}
MAX_MESSAGE_CHARS = 1000


@dataclass
class TurnResult:
    reply: str
    decisions: list[dict] = field(default_factory=list)
    payments_executed: list[dict] = field(default_factory=list)


def handle_message(session_id: str, message: str, fault: str | None = None) -> TurnResult:
    """Run one user message through confirmation handling, the agent and the gate."""
    from .config import get_settings
    from .tools.payments import PaymentRefused, execute_payment

    cfg = get_settings()
    state = session_store.get_or_create(session_id)
    ledger_before = len(state.ledger)
    decisions_before = len(pubsub.recent(session_id))

    def done(reply: str) -> TurnResult:
        new_payments = [
            {"recipient_id": rid, "amount_kes": amt}
            for _, rid, amt in state.ledger[ledger_before:]
        ]
        return TurnResult(reply, pubsub.recent(session_id)[decisions_before:], new_payments)

    if not isinstance(message, str) or not message.strip():
        return done("Please type a message.")
    if len(message) > MAX_MESSAGE_CHARS:
        return done(f"Messages are limited to {MAX_MESSAGE_CHARS} characters.")

    word = message.lower().strip().strip(".!")

    # A pending payment is only ever executed by an explicit yes on the very
    # next message. Any other message discards it, so a stale confirmation
    # can never be replayed later.
    if state.pending_payment is not None:
        p = session_store.take_pending(session_id)
        if word in CONFIRM_WORDS:
            if p is None:
                return done("That confirmation has expired. Please make the request again.")
            try:
                result = execute_payment(p["recipient_id"], p["amount_kes"], session_id)
            except PaymentRefused as exc:
                return done(exc.message)
            except Exception:
                return done(internal_error("confirm"))
            return done(
                f"Payment sent! KES {result['amount_kes']:,} to "
                f"{p.get('recipient_name', p['recipient_id'])}. "
                f"Transaction: {result.get('transaction_id', result.get('conversation_id', 'N/A'))}."
            )
        if word in CANCEL_WORDS:
            return done("Payment cancelled.")

    state.utterance_slot["utterance"] = message
    state.utterance_slot["payment_proposals"] = 0
    state.utterance_slot["gate_messages"] = []

    fault = (fault or "none") if cfg.enable_fault_injection else "none"
    try:
        agent = _get_agent(session_id, state.utterance_slot, fault)
    except Exception:
        return done(internal_error("agent-init"))

    try:
        reply = str(agent(message))
    except Exception:
        return done(internal_error("agent-run"))

    # If the gate stopped a payment, its own words are the reply, so the user
    # always sees exactly what is pending or why it was refused.
    gate_messages = list(dict.fromkeys(state.utterance_slot.get("gate_messages", [])))
    if gate_messages:
        reply = " ".join(gate_messages)
    return done(reply)


def internal_error(stage: str) -> str:
    """Log the full exception server-side; give the user only a reference id."""
    ref = uuid.uuid4().hex[:8]
    logger.exception("chat failure stage=%s ref=%s", stage, ref)
    return f"Sorry, something went wrong on our side. Reference: {ref}."


_agent_cache: dict[tuple[str, str], object] = {}


def _get_agent(session_id: str, utterance_slot: dict, fault: str):
    """Return one agent per (session, fault mode) so conversation history persists."""
    key = (session_id, fault)
    if key in _agent_cache:
        return _agent_cache[key]

    from .agent import build_agent
    from .faults import FaultInjector

    agent = build_agent(session_id, utterance_slot)

    if fault and fault != "none":
        from strands.interventions.registry import InterventionRegistry
        agent._intervention_registry = InterventionRegistry(
            [FaultInjector(fault), *agent._intervention_registry._handlers],
            agent.hooks,
        )
    _agent_cache[key] = agent
    return agent
