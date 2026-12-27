"""Streaming SSE chat router for Genie web agent."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.agent.genie import run_genie_turn_stream
from app.auth.security import get_current_user
from app.config import settings
from app.db.models import ChatMessage, ChatState, Order, User
from app.db.session import SessionLocal, get_db
from app.services import commerce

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


ORDER_POLL_SECONDS = 3.0
ORDER_STREAM_SECONDS = 300.0  # the browser then connects again, which also checks its login again


def _order_statuses(user_id: int) -> list[dict]:
    """This user's unfinished orders, and ones finished in the last few minutes, as the Orders page would show them."""
    with SessionLocal() as db:
        user = db.get(User, user_id)
        recent = datetime.now(timezone.utc) - timedelta(minutes=5)
        rows = (
            db.query(Order.id)
            .filter(Order.user_id == user_id)
            .filter(or_(Order.status.not_in(("DELIVERED", "CANCELLED")), Order.updated_at >= recent))
            .order_by(Order.created_at)
            .all()
        )
        orders = [commerce.get_order(db, user, order_id) for (order_id,) in rows]
    return [
        {"type": "order_status", "order_id": o["id"], "status": o["status"], "restaurant_name": o["restaurant_name"],
         "eta_minutes": o["eta_minutes"]}
        for o in orders
    ]  # fmt: skip


async def order_update_events(user_id: int):
    """One event for each order's current status, then one whenever a status changes."""
    sent: dict[str, str] = {}
    loop = asyncio.get_running_loop()
    end = loop.time() + ORDER_STREAM_SECONDS
    while loop.time() < end:
        for event in await asyncio.to_thread(_order_statuses, user_id):
            if sent.get(event["order_id"]) != event["status"]:
                sent[event["order_id"]] = event["status"]
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        yield ": waiting\n\n"  # keeps the connection open, and shows when the browser has gone
        await asyncio.sleep(ORDER_POLL_SECONDS)


@router.get("/order-updates")
async def order_updates(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user_id = user.id
    db.close()  # do not hold a pooled connection while the stream is open
    return StreamingResponse(
        order_update_events(user_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
