"""FastAPI server for PesaGuard."""

from __future__ import annotations

import asyncio
import json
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
    from .chat import handle_message

    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(
        None, lambda: handle_message(req.session_id, req.message, req.fault)
    )
    return ChatResponse(reply=result.reply, session_id=req.session_id)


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
