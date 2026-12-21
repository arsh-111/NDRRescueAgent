"""Eval hooks: the exact contract from CLAUDE.md §2. Do not rename fields or wrap responses.

Phase 1 stub: persists the conversation but does not yet read the NDR from the TMS or run the agent.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Conversation
from app.db.session import get_session
from app.tms.tenancy import fingerprint


def require_enabled() -> None:
    if not get_settings().eval_hooks_enabled:
        raise HTTPException(status_code=404)


router = APIRouter(prefix="/api/eval", dependencies=[Depends(require_enabled)])


class StartRequest(BaseModel):
    awb: str
    tms_api_key: str


class MessageRequest(BaseModel):
    text: str


class OutMessage(BaseModel):
    text: str


class StartResponse(BaseModel):
    conversation_id: str
    messages: list[OutMessage]


class MessagesResponse(BaseModel):
    messages: list[OutMessage]


@router.post("/conversations", response_model=StartResponse)
async def start_conversation(req: StartRequest, db: AsyncSession = Depends(get_session)) -> StartResponse:
    conv = Conversation(id=str(uuid.uuid4()), tenant_fp=fingerprint(req.tms_api_key), awb=req.awb)
    db.add(conv)
    await db.commit()
    # TODO(next session): read the NDR via TMSClient(req.tms_api_key) and run the orchestrator.
    return StartResponse(conversation_id=conv.id, messages=[OutMessage(text="Hello! (agent not wired yet)")])


@router.post("/conversations/{conversation_id}/messages", response_model=MessagesResponse)
async def post_message(
    conversation_id: str, req: MessageRequest, db: AsyncSession = Depends(get_session)
) -> MessagesResponse:
    if await db.get(Conversation, conversation_id) is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    # TODO(next session): orchestrator.handle(...) and await this conversation's outbox before returning.
    return MessagesResponse(messages=[])
