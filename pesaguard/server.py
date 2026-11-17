"""FastAPI server for PesaGuard."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel

from .guard.pubsub import subscribe, unsubscribe

WEB_DIR = Path(__file__).parent.parent / "web"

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


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    from . import session_store
    from .agent import build_agent

    state = session_store.get_or_create(req.session_id)
    state.utterance_slot["utterance"] = req.message

    # Check for confirmation of a pending payment
    confirm_words = {"yes", "ndio", "sawa", "yeah", "yep", "ok", "okay"}
    cancel_words = {"no", "hapana", "cancel", "acha"}

    if state.pending_payment and req.message.lower().strip() in confirm_words:
        from .tools.payments import execute_payment
        p = state.pending_payment
        result = execute_payment(p["recipient_id"], p["amount_kes"])
        state.pending_payment = None
        reply = (
            f"Payment sent! KES {result['amount_kes']:,} to "
            f"{p.get('recipient_name', p['recipient_id'])}. "
            f"Transaction: {result.get('transaction_id', result.get('conversation_id', 'N/A'))}."
        )
        return ChatResponse(reply=reply, session_id=req.session_id)

    if state.pending_payment and req.message.lower().strip() in cancel_words:
        state.pending_payment = None
        return ChatResponse(reply="Payment cancelled.", session_id=req.session_id)

    fault = req.fault or "none"
    agent = _get_agent(req.session_id, state.utterance_slot, fault)

    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, lambda: agent(req.message))
    reply = str(result)
    return ChatResponse(reply=reply, session_id=req.session_id)


_agent_cache: dict[str, object] = {}


def _get_agent(session_id: str, utterance_slot: dict, fault: str):
    from .agent import build_agent
    from .faults import FaultInjector
    from strands import Agent

    agent = build_agent(session_id, utterance_slot)

    if fault and fault != "none":
        injector = FaultInjector(fault)
        from strands.interventions.registry import InterventionRegistry
        agent._intervention_registry = InterventionRegistry(
            [injector, *agent._intervention_registry._handlers],
            agent.hooks,
        )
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
