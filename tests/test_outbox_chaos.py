"""Chaos tests for write-back: every scenario must leave EXACTLY ONE change in the TMS (CLAUDE.md §6)."""

import random

import pytest
from sqlalchemy import select

from app.db.models import TimelineEvent, WritebackOutbox
from app.db.session import SessionLocal
from app.tms.fake import FakeTMS, SimulatedCrash, make_events
from app.tms.models import Action
from app.tms.ratelimit import reset_limiters
from app.tms.tenancy import fingerprint
from app.writeback.outbox import Outbox, idempotency_key, tag_for
from tests.tms_helpers import client_for

KEY = "sk_test_alpha"
FP = fingerprint(KEY)
AWB = "AWB000001"
SLOT = {"date": "2026-12-23", "slot": "morning"}


@pytest.fixture(autouse=True)
def _limiters():
    reset_limiters()


@pytest.fixture
def fake():
    f = FakeTMS()
    f.add_tenant(KEY, make_events(30))
    return f


def outbox_for(fake: FakeTMS, **client_overrides) -> Outbox:
    keys = {FP: KEY}
    return Outbox(SessionLocal, lambda fp: client_for(fake, keys[fp], **client_overrides))


async def enqueue(ob: Outbox, action=Action.RESCHEDULE, payload=SLOT, awb=AWB, episode="NDR1"):
    return await ob.enqueue(FP, awb, episode, action, payload, conversation_id="conv-1")


async def timeline_types(awb=AWB) -> list[str]:
    async with SessionLocal() as s:
        rows = await s.scalars(
            select(TimelineEvent).where(TimelineEvent.awb == awb).order_by(TimelineEvent.id)
        )
        return [r.type for r in rows]


async def row_status(row_id: int) -> str:
    async with SessionLocal() as s:
        return (await s.get(WritebackOutbox, row_id)).status


# --- the five required scenarios + Idempotency-Key ------------------------------------------------


@pytest.mark.parametrize("honour_idempotency", [True, False])
@pytest.mark.parametrize("loss", ["lost_timeout", "lost_500"])
async def test_lost_response_on_successful_write(fake, loss, honour_idempotency):
    fake.honour_idempotency = honour_idempotency  # verify-after-write must protect us even without TMS dedupe
    fake.inject(loss, on="write")
    ob = outbox_for(fake)
    row = await enqueue(ob)
    assert await ob.process(row.id) == "done"
    assert len(fake.changes(AWB, Action.RESCHEDULE)) == 1
    types = await timeline_types()
    assert types.count("writeback_attempted") == 1 and types[-1] == "writeback_verified"


async def test_500_then_success(fake):
    fake.inject("500", times=2, on="write")
    ob = outbox_for(fake)
    row = await enqueue(ob)
    assert await ob.process(row.id) == "done"
    assert len(fake.changes(AWB)) == 1


async def test_429_burst(fake):
    fake.inject("429", times=6, retry_after=0.01)  # hits reads and writes alike
    ob = outbox_for(fake, max_attempts=10)
    row = await enqueue(ob)
    assert await ob.process(row.id) == "done"
    assert len(fake.changes(AWB)) == 1


async def test_duplicate_enqueue_is_one_row_and_one_write(fake):
    ob = outbox_for(fake)
    a = await enqueue(ob)
    b = await enqueue(ob)  # customer said "yes" twice
    assert a.id == b.id
    await ob.process(a.id)
    await ob.process(b.id)
    await ob.process_pending()
    assert len(fake.changes(AWB)) == 1


@pytest.mark.parametrize("honour_idempotency", [True, False])
async def test_restart_after_write_landed_before_result_recorded(fake, honour_idempotency):
    fake.honour_idempotency = honour_idempotency
    fake.inject("crash", on="write")
    row = await enqueue(outbox_for(fake))
    with pytest.raises(SimulatedCrash):
        await outbox_for(fake).process(row.id)
    assert await row_status(row.id) == "in_flight"

    # "new process": fresh Outbox + clients, picks up in-flight rows
    assert await outbox_for(fake).process_pending() == {row.id: "done"}
    assert len(fake.changes(AWB)) == 1
    assert (await timeline_types())[-1] == "writeback_verified"


async def test_restart_before_write_was_sent(fake):
    row = await enqueue(outbox_for(fake))
    async with SessionLocal() as s:  # simulate: marked in_flight, then the process died before sending
        r = await s.get(WritebackOutbox, row.id)
        r.status, r.attempts = "in_flight", 1
        await s.commit()
    assert await outbox_for(fake).process_pending() == {row.id: "done"}
    assert len(fake.changes(AWB)) == 1


async def test_idempotency_key_is_deterministic_and_sent(fake):
    ob = outbox_for(fake)
    row = await enqueue(ob)
    assert row.idempotency_key == idempotency_key(FP, AWB, "NDR1", Action.RESCHEDULE)
    assert idempotency_key(FP, AWB, "NDR2", Action.RESCHEDULE) != row.idempotency_key
    await ob.process(row.id)
    writes = [r for r in fake.requests if r.method == "POST"]
    assert [w.headers["Idempotency-Key"] for w in writes] == [row.idempotency_key]


# --- read-before-write, conflicts and permanent errors -------------------------------------------


async def test_already_applied_is_skipped_without_writing(fake):
    fake.tenants[KEY].shipments[AWB].update(next_attempt=dict(SLOT), status="REATTEMPT_SCHEDULED")
    ob = outbox_for(fake)
    row = await enqueue(ob)
    assert await ob.process(row.id) == "skipped"
    assert fake.changes() == []
    assert (await timeline_types())[-1] == "writeback_skipped_already_applied"


async def test_rto_never_written_over_a_reschedule(fake):
    ob = outbox_for(fake)
    await ob.process((await enqueue(ob)).id)
    rto = await enqueue(ob, action=Action.RTO, payload={})
    assert await ob.process(rto.id) == "blocked"
    assert fake.changes(AWB, Action.RTO) == []
    assert (await timeline_types())[-1] == "writeback_failed"


async def test_unserviceable_pincode_fails_without_change(fake):
    fake.serviceable = lambda p: p != "560038"
    ob = outbox_for(fake)
    row = await enqueue(
        ob,
        Action.ADDRESS_UPDATE,
        {
            "line1": "Flat 302, Shanti Apartments",
            "landmark": "SBI ATM",
            "city": "Bengaluru",
            "pincode": "560038",
        },
    )
    assert await ob.process(row.id) == "failed"
    assert fake.changes() == []


@pytest.mark.parametrize(
    "action,payload",
    [
        (
            Action.ADDRESS_UPDATE,
            {
                "line1": "Flat 302, Shanti Apartments",
                "landmark": "SBI ATM",
                "city": "Mumbai",
                "pincode": "400021",
            },
        ),
        (Action.RTO, {}),
        (Action.PREPAID_SWITCH, {}),
        (Action.OPT_OUT, {}),
    ],
)
async def test_every_action_lost_response_exactly_once(fake, action, payload):
    fake.honour_idempotency = False
    fake.inject("lost_timeout", on="write")
    ob = outbox_for(fake)
    row = await enqueue(ob, action, payload)
    assert await ob.process(row.id) == "done"
    assert len(fake.changes(AWB, action)) == 1


async def test_random_chaos_many_shipments(fake):
    """30% of all calls fail in random ways (500, 429, connect error, lost response)."""
    fake.honour_idempotency = False
    fake.chaos = (random.Random(42), 0.3)
    ob = outbox_for(fake, max_attempts=12)
    awbs = [f"AWB{i:06d}" for i in range(20)]
    for awb in awbs:
        await enqueue(ob, awb=awb, episode=f"NDR-{awb}")
    results = await ob.process_pending()
    assert set(results.values()) == {"done"}
    for awb in awbs:
        assert len(fake.changes(awb)) == 1, awb


async def test_tenants_use_their_own_keys(fake):
    fake.add_tenant("sk_test_beta", make_events(2, prefix="BETA"))
    keys = {FP: KEY, fingerprint("sk_test_beta"): "sk_test_beta"}
    ob = Outbox(SessionLocal, lambda fp: client_for(fake, keys[fp]))
    a = await ob.enqueue(FP, AWB, "E1", Action.RTO, {})
    b = await ob.enqueue(fingerprint("sk_test_beta"), "BETA000001", "E1", Action.RTO, {})
    assert a.idempotency_key != b.idempotency_key
    await ob.process_pending()
    assert {(w[0], w[1]) for w in fake.writes} == {(KEY, AWB), ("sk_test_beta", "BETA000001")}


# --- behaviour verified on the real sandbox (docs/tms-api.md) ------------------------------------


async def test_write_tags_land_in_tms_timeline_and_verify_uses_them(fake):
    fake.inject("lost_timeout", on="write")
    ob = outbox_for(fake)
    row = await enqueue(ob, Action.RTO, {})
    assert await ob.process(row.id) == "done"
    tag = tag_for(row.idempotency_key)
    events = fake.tenants[KEY].shipments[AWB]["timeline"]
    assert [e["event"] for e in events if tag in e["detail"]] == ["RTO_CONFIRMED"]
    assert len(fake.changes(AWB, Action.RTO)) == 1


async def test_reschedule_after_rto_is_blocked(fake):
    # The real TMS accepts a reattempt on an RTO_CONFIRMED shipment; we must not send it.
    fake.tenants[KEY].shipments[AWB]["status"] = "RTO_CONFIRMED"
    ob = outbox_for(fake)
    row = await enqueue(ob)
    assert await ob.process(row.id) == "blocked"
    assert fake.changes() == []


async def test_address_write_sends_city(fake):
    ob = outbox_for(fake)
    payload = {"line1": "12, MG Road", "landmark": "temple", "city": "Chennai", "pincode": "600020"}
    row = await enqueue(ob, Action.ADDRESS_UPDATE, payload)
    assert await ob.process(row.id) == "done"
    assert fake.changes(AWB)[0][3] == payload
    assert fake.tenants[KEY].shipments[AWB]["address"]["city"] == "Chennai"
