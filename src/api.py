from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import Literal
import uuid

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from src.agent import OpsPilotAgent
from src.database import (
    close_pool,
    count_stored_sessions,
    delete_chat_history,
    fetch_access_logs,
    fetch_all_employees,
    fetch_chat_history,
    fetch_tickets,
    init_db,
    reset_db,
    review_access_request,
    save_chat_turn,
    seed_data,
)
from src.security import (
    enforce_chat_rate_limit,
    get_chat_rate_limit,
    require_admin_key,
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_data()
    yield
    close_pool()


app = FastAPI(
    title="OpsPilot AI — IT Helpdesk & RBAC Agent",
    version="2.0.0",
    lifespan=lifespan,
)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: str | None = None


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    provider: str


class AccessReviewRequest(BaseModel):
    decision: Literal["granted", "denied"]
    reviewer_note: str = Field(default="", max_length=200)


@app.get("/", include_in_schema=False)
def serve_ui():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="UI file static/index.html not found.")
    return FileResponse(index_file)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "version": "2.0.0",
        "provider": os.getenv("LLM_PROVIDER", "gemini"),
        "model": os.getenv("LLM_MODEL", "gemini-3.5-flash-lite"),
        "fallback_provider": os.getenv("FALLBACK_LLM_PROVIDER", "") or None,
        "stored_sessions": count_stored_sessions(),
        "admin_auth_enabled": bool(os.getenv("ADMIN_API_KEY", "").strip()),
        "chat_rate_limit_per_min": get_chat_rate_limit(),
    }


@app.get("/admin/verify", dependencies=[Depends(require_admin_key)])
def verify_admin():
    return {"authenticated": True}


@app.post(
    "/chat",
    response_model=ChatResponse,
    dependencies=[Depends(enforce_chat_rate_limit)],
)
def chat(req: ChatRequest):
    raw_sid = (req.session_id or "").strip()
    if not raw_sid or raw_sid.lower() == "null":
        session_id = str(uuid.uuid4())
    else:
        session_id = raw_sid[:64]

    history = fetch_chat_history(session_id, limit=40)
    agent = OpsPilotAgent(temperature=0.0, history=history)

    try:
        reply = agent.send_message(req.message)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Agent execution failed: {exc}") from exc

    save_chat_turn(
        session_id=session_id,
        user_message=req.message,
        assistant_reply=reply,
        provider=agent.active_provider,
    )

    return ChatResponse(
        session_id=session_id,
        reply=reply,
        provider=agent.active_provider,
    )


@app.get("/sessions/{session_id}/messages")
def get_session_messages(session_id: str, limit: int = 40):
    messages = fetch_chat_history(session_id, limit=limit)
    return {"session_id": session_id, "messages": messages}


@app.delete("/sessions/{session_id}")
def clear_session(session_id: str):
    deleted_count = delete_chat_history(session_id)
    return {
        "session_id": session_id,
        "cleared": deleted_count > 0,
        "deleted_messages": deleted_count,
    }


@app.get("/employees")
def list_employees():
    return {"employees": fetch_all_employees()}


@app.get("/tickets")
def list_tickets(limit: int = 30):
    return {"tickets": fetch_tickets(limit=limit)}


@app.get("/access-logs")
def list_access_logs(limit: int = 30):
    return {"access_logs": fetch_access_logs(limit=limit)}


@app.post(
    "/access-logs/{log_id}/review",
    dependencies=[Depends(require_admin_key)],
)
def review_access(log_id: int, req: AccessReviewRequest):
    updated = review_access_request(
        log_id=log_id,
        decision=req.decision,
        reviewer_note=req.reviewer_note,
    )
    if updated is None:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Access log #{log_id} was not found or is no longer in "
                "'pending_security_approval' status."
            ),
        )
    return {"status": "updated", "log": updated}


@app.post("/reset-db", dependencies=[Depends(require_admin_key)])
def reset_database():
    reset_db()
    return {
        "status": "reset",
        "message": "Database re-seeded with 10 employees and all persisted sessions cleared.",
    }