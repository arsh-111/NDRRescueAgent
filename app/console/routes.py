"""Ops console API: live list + filters, conversation + timeline, takeover / hand back, send as ops, metrics.

The console shows customer messages (PII), so it needs CONSOLE_TOKEN as a Bearer header (never a query
parameter: URLs land in access logs). With no token configured the console is off (404).
Metric definitions are the ones in docs/discovery.md.
"""

import asyncio
import hmac
import json
import statistics
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.agent.orchestrator import get_orchestrator
from app.config import get_settings
from app.db.models import Conversation, Message, NdrEvent, TimelineEvent
from app.db.session import SessionLocal
from app.timeline.service import iso
from app.voice.twilio import VoiceError

RESCUED = {"reschedule", "address_update", "prepaid_switch"}


def require_ops(request: Request) -> str:
    if not get_settings().console_auth:
        return "ops"
    want = get_settings().console_token
    if not want:
        raise HTTPException(404)
    auth = request.headers.get("authorization", "")
    got = auth[7:] if auth.lower().startswith("bearer ") else ""
    if not hmac.compare_digest(got.encode(), want.encode()):
        raise HTTPException(401, "console token required")
    return "ops"


router = APIRouter(prefix="/api/console", dependencies=[Depends(require_ops)])


def _row(c: Conversation, reason: str | None, last: Message | None) -> dict[str, Any]:
    return {
        "id": c.id,
        "awb": c.awb,
        "tenant_fp": c.tenant_fp,
        "status": c.status,
        "needs_human": c.status == "needs_human",
        "taken_over": c.taken_over,
        "language": c.language,
        "reason_code": reason,
        "brand": (c.state or {}).get("brand"),
        "outcome": (c.outcome or {}).get("action"),
        "last_message": last.text[:120] if last else None,
        "last_sender": last.sender if last else None,
        "updated_at": iso(c.updated_at),
        "created_at": iso(c.created_at),
    }


@router.get("/conversations")
async def list_conversations(
    status: str | None = None,
    reason_code: str | None = None,
    language: str | None = None,
    brand: str | None = None,
    needs_human: bool | None = None,
    limit: int = Query(200, le=1000),
) -> list[dict[str, Any]]:
    async with SessionLocal() as s:
        q = (
            select(Conversation, NdrEvent.reason_code)
            .outerjoin(NdrEvent, NdrEvent.id == Conversation.ndr_event_id)
            .order_by(Conversation.updated_at.desc())
        )
        if status:
            q = q.where(Conversation.status == status)
        if needs_human is not None:
            q = q.where((Conversation.status == "needs_human") == needs_human)
        if reason_code:
            q = q.where(NdrEvent.reason_code == reason_code)
        if language:
            q = q.where(Conversation.language == language)
        rows = (await s.execute(q)).all()
        if brand:  # brand lives in the JSON state; filtered here (pilot volumes)
            rows = [r for r in rows if (r[0].state or {}).get("brand") == brand]
        rows = rows[:limit]
        ids = [c.id for c, _ in rows]
        last_ids = (
            select(func.max(Message.id))
            .where(Message.conversation_id.in_(ids))
            .group_by(Message.conversation_id)
        )
        latest = await s.scalars(select(Message).where(Message.id.in_(last_ids)))
        last = {m.conversation_id: m for m in latest}
        return [_row(c, reason, last.get(c.id)) for c, reason in rows]


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: str) -> dict[str, Any]:
    async with SessionLocal() as s:
        conv = await s.get(Conversation, conversation_id)
        if conv is None:
            raise HTTPException(404)
        ndr = await s.get(NdrEvent, conv.ndr_event_id) if conv.ndr_event_id else None
        msgs = await s.scalars(select(Message).where(Message.conversation_id == conv.id).order_by(Message.id))
        tl = await s.scalars(
            select(TimelineEvent)
            .where(TimelineEvent.tenant_fp == conv.tenant_fp, TimelineEvent.awb == conv.awb)
            .order_by(TimelineEvent.id)
        )
        return {
            **_row(conv, ndr.reason_code if ndr else None, None),
            "courier_remark": ndr.courier_remark if ndr else None,
            "stage": (conv.state or {}).get("stage"),
            "messages": [
                {"id": m.id, "sender": m.sender, "text": m.text, "at": iso(m.created_at), "nlu": m.nlu}
                for m in msgs
            ],
            "timeline": [
                {
                    "id": e.id,
                    "type": e.type,
                    "conversation_id": e.conversation_id,
                    "data": e.data,
                    "at": iso(e.created_at),
                }
                for e in tl
            ],  # fmt: skip
        }


@router.post("/conversations/{conversation_id}/takeover")
async def takeover(conversation_id: str) -> dict[str, Any]:
    try:
        conv = await get_orchestrator().set_takeover(conversation_id, True)
    except KeyError:
        raise HTTPException(404) from None
    return {"id": conv.id, "taken_over": conv.taken_over}


@router.post("/conversations/{conversation_id}/handback")
async def handback(conversation_id: str) -> dict[str, Any]:
    try:
        conv = await get_orchestrator().set_takeover(conversation_id, False)
    except KeyError:
        raise HTTPException(404) from None
    return {"id": conv.id, "taken_over": conv.taken_over}


@router.post("/conversations/{conversation_id}/call")
async def call_customer(conversation_id: str) -> dict[str, Any]:
    try:
        sid = await get_orchestrator().call_customer(conversation_id)
    except KeyError:
        raise HTTPException(404) from None
    except VoiceError as e:
        raise HTTPException(409, str(e)) from None
    return {"call_sid": sid}


class OpsMessage(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


@router.post("/conversations/{conversation_id}/messages")
async def send_as_ops(conversation_id: str, body: OpsMessage) -> dict[str, Any]:
    try:
        text = await get_orchestrator().send_ops(conversation_id, body.text.strip())
    except KeyError:
        raise HTTPException(404) from None
    except PermissionError:
        raise HTTPException(409, "customer opted out: no further messages") from None
    except ValueError:
        raise HTTPException(422, "blocked: this chat cannot promise refunds or discounts") from None
    return {"text": text}


def _median_minutes(deltas: list[float]) -> float | None:
    return round(statistics.median(deltas) / 60, 1) if deltas else None


@router.get("/metrics")
async def metrics() -> dict[str, Any]:
    # shortcut: computed in Python over all rows; fine at pilot volume, use SQL aggregates past ~50k.
    async with SessionLocal() as s:
        convs = list(await s.scalars(select(Conversation)))
        dirs = (await s.execute(select(Message.conversation_id, Message.direction).distinct())).all()
        kinds = ["outcome_confirmed", "takeover_started", "llm_call"]
        events = list(await s.scalars(select(TimelineEvent).where(TimelineEvent.type.in_(kinds))))
        attempted = dict((await s.execute(select(NdrEvent.id, NdrEvent.attempted_at))).all())
    out_ids = {c for c, d in dirs if d == "out"}
    in_ids = {c for c, d in dirs if d == "in"}
    contacted = [c for c in convs if c.id in out_ids]
    resolved = [c for c in convs if c.status == "resolved"]
    rescued = [c for c in resolved if (c.outcome or {}).get("action") in RESCUED]
    confirmed_at: dict[str, datetime] = {}
    took_over: set[str] = set()
    actual = paid = 0.0
    for e in events:
        if e.type == "outcome_confirmed" and e.conversation_id:
            confirmed_at[e.conversation_id] = e.created_at  # the last confirmation wins (change of mind)
        elif e.type == "takeover_started" and e.conversation_id:
            took_over.add(e.conversation_id)
        elif e.type == "llm_call":
            actual += float(e.data.get("cost_inr", 0))
            paid += float(e.data.get("paid_equiv_inr", 0))
    deltas = []
    for c in resolved:
        start = attempted.get(c.ndr_event_id or 0) or c.created_at
        end = confirmed_at.get(c.id)
        if end and start:
            if start.tzinfo is None or end.tzinfo is None:  # SQLite drops tz info
                start, end = start.replace(tzinfo=None), end.replace(tzinfo=None)
            deltas.append((end - start).total_seconds())
    n = len(contacted)

    def rate(k: int) -> float | None:
        return round(100 * k / n, 1) if n else None

    return {
        "conversations": len(convs),
        "contacted": n,
        "responded": len([c for c in contacted if c.id in in_ids]),
        "resolved": len(resolved),
        "rescued": len(rescued),
        "rescued_pct": rate(len(rescued)),
        "median_minutes_to_resolve": _median_minutes(deltas),
        "opt_out_pct": rate(len([c for c in contacted if c.status == "closed_opt_out"])),
        "takeover_pct": rate(len([c for c in contacted if c.id in took_over])),
        "needs_human": len([c for c in convs if c.status == "needs_human"]),
        "llm_cost_inr": round(actual, 4),
        "llm_paid_equiv_inr": round(paid, 4),
        "inr_per_rescued": round(actual / len(rescued), 4) if rescued else None,
        "paid_equiv_inr_per_rescued": round(paid / len(rescued), 4) if rescued else None,
    }


async def timeline_after(last_id: int) -> list[TimelineEvent]:
    async with SessionLocal() as s:
        q = select(TimelineEvent).where(TimelineEvent.id > last_id).order_by(TimelineEvent.id).limit(500)
        return list(await s.scalars(q))


@router.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    """Server-Sent Events: one `data:` line per new timeline event; the console refetches what changed."""

    async def gen() -> AsyncIterator[str]:
        async with SessionLocal() as s:
            last = await s.scalar(select(func.max(TimelineEvent.id))) or 0
        yield ": connected\n\n"
        while not await request.is_disconnected():
            # shortcut: 1 s DB poll (only committed rows, any process); LISTEN/NOTIFY if it lags.
            for e in await timeline_after(last):
                last = e.id
                yield "data: " + json.dumps({"conversation_id": e.conversation_id, "type": e.type}) + "\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
