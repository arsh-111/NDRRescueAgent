import logging
import time

import pytest

from app.tms import schema
from app.tms.client import TMSError, create_tenant
from app.tms.models import Action
from app.tms.ratelimit import reset_limiters
from tests.fake_tms import FakeTMS, make_events
from tests.tms_helpers import client_for

KEY = "sk_test_alpha"


@pytest.fixture(autouse=True)
def _limiters():
    reset_limiters()


@pytest.fixture
def fake():
    f = FakeTMS()
    f.add_tenant(KEY, make_events(120))
    return f


async def test_read_retries_500_then_succeeds(fake):
    fake.inject("500", times=2)
    shp = await client_for(fake, KEY).get_shipment("AWB000001")
    assert shp.awb == "AWB000001" and shp.reattempt is None
    assert len(fake.requests) == 3


async def test_read_retries_connect_error(fake):
    fake.inject("connect_error")
    assert (await client_for(fake, KEY).get_shipment("AWB000001")).awb == "AWB000001"


async def test_429_honours_retry_after(fake):
    fake.inject("429", times=2, retry_after=0.2)
    t0 = time.monotonic()
    await client_for(fake, KEY).get_shipment("AWB000001")
    assert time.monotonic() - t0 >= 0.39  # two Retry-After waits, not the 1ms backoff


async def test_gives_up_after_max_attempts(fake):
    fake.inject("500", times=10)
    with pytest.raises(TMSError) as e:
        await client_for(fake, KEY, max_attempts=3).get_shipment("AWB000001")
    assert e.value.status == 500 and len(fake.requests) == 3


async def test_4xx_is_not_retried(fake):
    with pytest.raises(TMSError) as e:
        await client_for(fake, KEY).get_shipment("NOPE")
    assert e.value.status == 404 and e.value.code == "NOT_FOUND" and len(fake.requests) == 1


async def test_pagination_walks_all_pages(fake):
    pages = [(p, evs) async for p, evs in client_for(fake, KEY).iter_ndr_pages()]
    assert [p for p, _ in pages] == [1, 2, 3]
    assert [len(e) for _, e in pages] == [50, 50, 20]
    assert len({e.ndr_id for _, evs in pages for e in evs}) == 120


async def test_pagination_resumes_from_checkpoint_and_respects_cap(fake):
    c = client_for(fake, KEY, page_cap=1)
    assert [p async for p, _ in c.iter_ndr_pages(start_page=2)] == [2]


async def test_page_cap_warning_only_when_truncated(fake, caplog):
    assert len([p async for p, _ in client_for(fake, KEY, page_cap=3).iter_ndr_pages()]) == 3
    assert "page cap" not in caplog.text
    assert len([p async for p, _ in client_for(fake, KEY, page_cap=2).iter_ndr_pages()]) == 2
    assert "page cap" in caplog.text


async def test_pagination_survives_faults(fake):
    fake.inject("500", times=2, on="read")
    fake.inject("429", retry_after=0.01, on="read")
    total = sum([len(evs) async for _, evs in client_for(fake, KEY).iter_ndr_pages()])
    assert total == 120


async def test_tenants_are_isolated(fake):
    fake.add_tenant("sk_test_beta", make_events(3, prefix="BETA"))
    beta = [e.awb async for _, evs in client_for(fake, "sk_test_beta").iter_ndr_pages() for e in evs]
    assert beta == ["BETA000000", "BETA000001", "BETA000002"]
    with pytest.raises(TMSError) as e:
        await client_for(fake, "sk_test_beta").get_shipment("AWB000001")
    assert e.value.status == 404


async def test_write_sends_idempotency_key_and_tms_dedupes(fake):
    c = client_for(fake, KEY)
    payload = {"date": "2026-12-23", "slot": "morning"}
    await c.write(Action.RESCHEDULE, "AWB000001", payload, idempotency_key="k-1")
    await c.write(Action.RESCHEDULE, "AWB000001", payload, idempotency_key="k-1")
    assert len(fake.changes("AWB000001")) == 1
    assert fake.requests[-1].headers[schema.IDEMPOTENCY_HEADER] == "k-1"


async def test_write_is_single_attempt(fake):
    fake.inject("500", on="write")
    with pytest.raises(TMSError):
        await client_for(fake, KEY).write(Action.RTO, "AWB000001", {}, idempotency_key="k-2")
    assert len(fake.requests) == 1  # the outbox, not the client, decides whether to resend


async def test_pincode_check(fake):
    c = client_for(fake, KEY)
    assert await c.is_serviceable("400013") is True
    assert await c.is_serviceable("40001") is False


async def test_create_tenant(fake):
    key = await create_tenant("http://fake-tms", transport=fake.transport())
    assert key.startswith("sk_fake_") and key in fake.tenants


async def test_logs_never_contain_the_api_key(fake, caplog):
    caplog.set_level(logging.DEBUG, logger="app.tms")
    fake.inject("500")
    await client_for(fake, KEY).get_shipment("AWB000001")
    assert caplog.records, "client should log each call"
    assert KEY not in caplog.text
    assert "status=500" in caplog.text and "attempt=1" in caplog.text
