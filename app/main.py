from __future__ import annotations

import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from .engine import VeraEngine
from .store import ContextStore

STARTED = time.time()
store = ContextStore()
engine = VeraEngine(store)
app = FastAPI(title="Vera Challenge Bot", version="2.0.0")


class ContextPush(BaseModel):
    scope: Literal["category", "merchant", "customer", "trigger"]
    context_id: str
    version: int = Field(ge=1)
    payload: dict[str, Any]
    delivered_at: str | None = None


class TickRequest(BaseModel):
    now: str
    available_triggers: list[str] = Field(default_factory=list)


class ReplyRequest(BaseModel):
    conversation_id: str
    merchant_id: str
    customer_id: str | None = None
    from_role: str
    message: str
    received_at: str
    turn_number: int


@app.get("/")
def root():
    return {"service": "vera-challenge-bot", "version": "2.0.0", "status": "ok", "docs": "/docs"}


@app.post("/v1/context")
def push_context(req: ContextPush, response: Response):
    accepted, reason, current_version = store.put(req.scope, req.context_id, req.version, req.payload, req.delivered_at)
    if not accepted and reason == "stale_version":
        response.status_code = 409
        return {"accepted": False, "reason": "stale_version", "current_version": current_version}
    if not accepted:
        raise HTTPException(status_code=400, detail=reason)
    return {"accepted": True, "ack_id": "ack_" + uuid.uuid4().hex[:12], "stored_at": datetime.now(timezone.utc).isoformat()}


@app.post("/v1/tick")
def tick(req: TickRequest):
    return {"actions": engine.tick(req.now, req.available_triggers)}


@app.post("/v1/reply")
def reply(req: ReplyRequest):
    return engine.reply(req.conversation_id, req.message)


@app.get("/v1/healthz")
def healthz():
    return {"status": "ok", "uptime_seconds": int(time.time() - STARTED), "contexts_loaded": store.counts()}


@app.get("/v1/metadata")
def metadata():
    return {
        "team_name": os.getenv("TEAM_NAME", "Ateeb Tahir"),
        "team_members": [x.strip() for x in os.getenv("TEAM_MEMBERS", "Ateeb Tahir").split(",") if x.strip()],
        "model": os.getenv("LLM_MODEL", "deterministic-hybrid-fallback"),
        "approach": "schema-agnostic trigger fallback + deterministic decision engine + grounded composer + validation + optional LiteLLM wording",
        "contact_email": os.getenv("CONTACT_EMAIL", "ateebtahir481@example.com"),
        "version": "2.0.0",
        "submitted_at": os.getenv("SUBMITTED_AT", datetime.now(timezone.utc).isoformat()),
    }
