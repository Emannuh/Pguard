"""FastAPI server for PesaGuard."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from pathlib import Path

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel

from .guard.pubsub import subscribe, unsubscribe

WEB_DIR = Path(__file__).parent.parent / "web"

logger = logging.getLogger("pesaguard")

app = FastAPI(title="PesaGuard")


class ChatRequest(BaseModel):
    session_id: str
    message: str
    fault: str | None = None


class ChatResponse(BaseModel):
    reply: str
    session_id: str


@app.get("/")
def index():
    index_file = WEB_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file), media_type="text/html")
    return HTMLResponse("<h1>PesaGuard</h1><p>index.html not found.</p>")


CONFIRM_WORDS = {"yes", "ndio", "ndiyo", "sawa", "yeah", "yep", "ok", "okay"}
CANCEL_WORDS = {"no", "hapana", "cancel", "acha"}


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    from . import session_store
    from .config import get_settings
    from .tools.payments import PaymentRefused, execute_payment

    cfg = get_settings()
    state = session_store.get_or_create(req.session_id)
    word = req.message.lower().strip().strip(".!")

    # A pending payment is only ever executed by an explicit yes on the very
    # next message. Any other message discards it, so a stale confirmation
    # can never be replayed later.
    if state.pending_payment is not None:
        p = session_store.take_pending(req.session_id)
        if word in CONFIRM_WORDS:
            if p is None:
                return ChatResponse(
                    reply="That confirmation has expired. Please make the request again.",
                    session_id=req.session_id,
                )
            try:
                result = execute_payment(p["recipient_id"], p["amount_kes"], req.session_id)
            except PaymentRefused as exc:
                return ChatResponse(reply=exc.message, session_id=req.session_id)
            except Exception:
                return ChatResponse(reply=_internal_error("confirm"), session_id=req.session_id)
            reply = (
                f"Payment sent! KES {result['amount_kes']:,} to "
                f"{p.get('recipient_name', p['recipient_id'])}. "
                f"Transaction: {result.get('transaction_id', result.get('conversation_id', 'N/A'))}."
            )
            return ChatResponse(reply=reply, session_id=req.session_id)
        if word in CANCEL_WORDS:
            return ChatResponse(reply="Payment cancelled.", session_id=req.session_id)

    state.utterance_slot["utterance"] = req.message
    state.utterance_slot["payment_proposals"] = 0

    fault = (req.fault or "none") if cfg.enable_fault_injection else "none"
    try:
        agent = _get_agent(req.session_id, state.utterance_slot, fault)
    except Exception:
        return ChatResponse(reply=_internal_error("agent-init"), session_id=req.session_id)

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(None, lambda: agent(req.message))
        reply = str(result)
    except Exception:
        reply = _internal_error("agent-run")
    return ChatResponse(reply=reply, session_id=req.session_id)


def _internal_error(stage: str) -> str:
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
        injector = FaultInjector(fault)
        from strands.interventions.registry import InterventionRegistry
        agent._intervention_registry = InterventionRegistry(
            [injector, *agent._intervention_registry._handlers],
            agent.hooks,
        )
    _agent_cache[key] = agent
    return agent


@app.get("/events")
async def events(session_id: str = Query(...)):
    q = subscribe(session_id)

    async def stream():
        try:
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=25.0)
                    data = event.model_dump(mode="json")
                    yield f"data: {json.dumps(data)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            unsubscribe(session_id, q)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
