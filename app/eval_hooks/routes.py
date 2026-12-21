"""Eval hooks: the exact contract from CLAUDE.md §2. Do not rename fields or wrap responses.

The TMS is read with the key from the request body (never our env key). The message endpoint returns only
after the agent has acted, including any TMS write-back (bounded by WRITEBACK_WAIT_S).
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.agent.orchestrator import get_orchestrator
from app.config import get_settings
from app.tms.client import TMSError, client_for, register_key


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
async def start_conversation(req: StartRequest) -> StartResponse:
    fp = register_key(req.tms_api_key)
    try:
        ndr = await client_for(fp).find_ndr(req.awb)
    except TMSError as e:
        raise HTTPException(status_code=502, detail=f"TMS error: {e.status} {e.code}") from e
    if ndr is None:
        raise HTTPException(status_code=404, detail="no NDR found for this AWB")
    conv_id, texts = await get_orchestrator().start(fp, ndr)
    return StartResponse(conversation_id=conv_id, messages=[OutMessage(text=t) for t in texts])


@router.post("/conversations/{conversation_id}/messages", response_model=MessagesResponse)
async def post_message(conversation_id: str, req: MessageRequest) -> MessagesResponse:
    try:
        texts = await get_orchestrator().handle(conversation_id, req.text)
    except KeyError as e:
        raise HTTPException(status_code=404, detail="conversation not found") from e
    return MessagesResponse(messages=[OutMessage(text=t) for t in texts])
