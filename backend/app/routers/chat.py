"""Streaming SSE chat router for Genie web agent."""

from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agent.genie import run_genie_turn_stream
from app.auth.security import get_current_user
from app.config import settings
from app.db.models import ChatMessage, ChatState, User
from app.db.session import SessionLocal, get_db

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: str = Field(default="default", max_length=64)


@router.get("/status")
def chat_status():
    return {
        "gemini_configured": bool(settings.gemini_api_key.strip()),
        "model": settings.gemini_model,
        "mode": "gemini" if settings.gemini_api_key.strip() else "local_fallback",
    }


@router.get("/history")
def chat_history(
    session_id: str = Query(default="default"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.user_id == user.id, ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id.asc())
        .all()
    )
    return {
        "messages": [
            {
                "id": r.id,
                "role": r.role,
                "content": r.content,
                "tool_calls": list(r.tool_calls or []),
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.delete("/history")
def clear_chat_history(
    session_id: Optional[str] = Query(default="default"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    db.query(ChatMessage).filter(ChatMessage.user_id == user.id, ChatMessage.session_id == session_id).delete()
    db.query(ChatState).filter(ChatState.user_id == user.id, ChatState.session_id == session_id).delete()
    db.commit()
    return {"cleared": True}


@router.post("/stream")
async def chat_stream(
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = user.id
    # FastAPI keeps this session until the stream ends. Release its connection now, or a few
    # chats waiting for Gemini would use up the pool and freeze the app for everyone.
    db.close()

    async def event_gen():
        db = SessionLocal()
        try:
            u = db.query(User).filter(User.id == user_id).first()
            async for ev in run_genie_turn_stream(db, u, payload.message.strip(), payload.session_id):
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        finally:
            db.close()

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
