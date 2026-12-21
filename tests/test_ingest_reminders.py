"""Poller (tail walk + ndr_id dedupe), webhook trigger, and the one-reminder-then-ops rule."""

from datetime import timedelta

from sqlalchemy import func, select

from app.agent.orchestrator import get_orchestrator
from app.db.models import Conversation, Message, TimelineEvent, utcnow
from app.db.session import SessionLocal
from app.tms import schema
from app.tms.client import client_for, register_key
from app.tms.fake import make_event, make_events, shared_fake
from app.tms.poller import poll_once


async def conversations() -> list[Conversation]:
    async with SessionLocal() as s:
        return list(await s.scalars(select(Conversation).order_by(Conversation.created_at)))


def new_tenant(events):
    key = shared_fake().create_tenant(events)
    fp = register_key(key)
    return key, fp


async def test_poller_starts_each_open_ndr_once_and_picks_up_new_ones():
    key, fp = new_tenant(make_events(70, prefix="P", mixed=True))  # 2 pages
    orch, client = get_orchestrator(), client_for(fp)
    assert await poll_once(orch, client) == 70
    assert await poll_once(orch, client) == 0  # tail page has nothing new: stop
    await client.request("POST", schema.SANDBOX_NDR_PATH, json={"reason_code": "COD_NOT_READY"})
    assert await poll_once(orch, client) == 1
    assert len(await conversations()) == 71


async def test_webhook_and_poller_dedupe_on_ndr_id(api):
    key, fp = new_tenant([make_event("WH1"), make_event("WH2", phone="9111111111")])
    for body in ({"event": "ndr.created", "data": {"awb": "WH1"}}, {"awb": "WH1"}, {"ndr": {"awb": "WH2"}}):
        r = await api.post(f"/api/webhooks/tms/{fp}", json=body)
        assert r.status_code == 202, r.text
    assert await poll_once(get_orchestrator(), client_for(fp)) == 0
    assert sorted(c.awb for c in await conversations()) == ["WH1", "WH2"]
    assert (await api.post("/api/webhooks/tms/unknown", json={"awb": "WH1"})).status_code == 404


async def _out_count(cid: str) -> int:
    async with SessionLocal() as s:
        q = select(func.count()).where(Message.conversation_id == cid, Message.direction == "out")
        return await s.scalar(q)


async def test_one_reminder_then_ops_never_a_second_reminder():
    key, fp = new_tenant([make_event("R1", phone="9222222222")])
    orch = get_orchestrator()
    cid, _ = await orch.start(fp, await client_for(fp).find_ndr("R1"))
    now = utcnow()
    assert await orch.tick(now + timedelta(minutes=5)) == {"reminded": 0, "handed_off": 0}
    assert await orch.tick(now + timedelta(minutes=31)) == {"reminded": 1, "handed_off": 0}
    assert await orch.tick(now + timedelta(minutes=70)) == {"reminded": 0, "handed_off": 1}
    assert await orch.tick(now + timedelta(days=2)) == {"reminded": 0, "handed_off": 0}
    assert await _out_count(cid) == 2  # greeting + exactly one reminder
    async with SessionLocal() as s:
        conv = await s.get(Conversation, cid)
        assert conv.status == "needs_human"
        types = list(await s.scalars(select(TimelineEvent.type).where(TimelineEvent.conversation_id == cid)))
    assert types.count("reminder_sent") == 1 and "handoff_requested" in types
    assert not any(t.startswith("writeback") for t in types)  # silence never writes an outcome (no auto-RTO)


async def test_no_reminder_when_customer_spoke_last_or_opted_out():
    key, fp = new_tenant([make_event("R2", phone="9333333333"), make_event("R3", phone="9444444444")])
    orch, client = get_orchestrator(), client_for(fp)
    waiting_on_us, _ = await orch.start(fp, await client.find_ndr("R2"))
    opted, _ = await orch.start(fp, await client.find_ndr("R3"))
    await orch.handle(opted, "STOP")
    async with SessionLocal() as s:  # customer message last: nothing to remind about
        s.add(Message(conversation_id=waiting_on_us, direction="in", sender="customer", text="..."))
        await s.commit()
    assert await orch.tick(utcnow() + timedelta(hours=3)) == {"reminded": 0, "handed_off": 0}


async def test_eval_path_timeout_does_not_cancel_the_write(monkeypatch):
    import asyncio

    from app.config import get_settings
    from app.tms.models import Action

    key, fp = new_tenant([make_event("T1", phone="9555555555")])
    orch = get_orchestrator()
    cid, _ = await orch.start(fp, await client_for(fp).find_ndr("T1"))
    await orch.handle(cid, "tomorrow evening")
    monkeypatch.setattr(get_settings(), "writeback_wait_s", 0.0)
    replies = await orch.handle(cid, "yes")
    assert "team will confirm" in replies[0]  # answered without waiting for the TMS
    await asyncio.gather(*orch._bg)
    assert len(shared_fake().changes("T1", Action.RESCHEDULE)) == 1
