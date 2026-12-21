"""Customer channel (WhatsApp-style web chat). The conversation id (a random UUID) is the customer's link.

Same orchestrator path as the eval hooks; the stream pushes messages sent later (ops replies, the reminder).
"""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agent.orchestrator import get_orchestrator
from app.db.models import Conversation, Message
from app.db.session import SessionLocal
from app.timeline.service import iso

router = APIRouter(prefix="/api/chat")


def _msg(m: Message) -> dict[str, Any]:
    return {"id": m.id, "from": "customer" if m.direction == "in" else "dellivery", "text": m.text,
            "at": iso(m.created_at)}  # fmt: skip


async def messages_after(conversation_id: str, last_id: int) -> list[Message]:
    async with SessionLocal() as s:
        q = select(Message).where(Message.conversation_id == conversation_id, Message.id > last_id)
        return list(await s.scalars(q.order_by(Message.id)))


@router.get("/{conversation_id}")
async def history(conversation_id: str) -> dict[str, Any]:
    async with SessionLocal() as s:
        conv = await s.get(Conversation, conversation_id)
        if conv is None:
            raise HTTPException(404)
        brand = (conv.state or {}).get("brand")
    msgs = [_msg(m) for m in await messages_after(conv.id, 0)]
    return {"brand": brand, "language": conv.language, "messages": msgs}


class CustomerMessage(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/{conversation_id}/messages")
async def send(conversation_id: str, body: CustomerMessage) -> dict[str, Any]:
    try:
        replies = await get_orchestrator().handle(conversation_id, body.text)
    except KeyError:
        raise HTTPException(404) from None
    return {"messages": [{"text": t} for t in replies]}


@router.get("/{conversation_id}/stream")
async def stream(conversation_id: str, request: Request, after: int = 0) -> StreamingResponse:
    async with SessionLocal() as s:
        if await s.get(Conversation, conversation_id) is None:
            raise HTTPException(404)

    async def gen() -> AsyncIterator[str]:
        last = after
        yield ": connected\n\n"
        while not await request.is_disconnected():
            for m in await messages_after(conversation_id, last):  # shortcut: 1 s DB poll, as in the console
                last = m.id
                yield "data: " + json.dumps(_msg(m), ensure_ascii=False) + "\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
