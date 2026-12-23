"""Ops console: auth, list + filters, takeover silences the agent, send-as-ops guards, metrics, customer chat."""

import pytest

from app.config import get_settings
from app.console.routes import timeline_after
from app.tms.fake import make_event, shared_fake

TOKEN = "test-console-token"
H = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(autouse=True)
def console_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "console_token", TOKEN)


async def start(api, events, awb):
    key = shared_fake().create_tenant(events)
    r = await api.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
    assert r.status_code == 200, r.text
    return r.json()["conversation_id"]


async def say(api, cid, text):
    r = await api.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return [m["text"] for m in r.json()["messages"]]


async def test_console_needs_the_token_and_is_off_without_one(api, monkeypatch):
    assert (await api.get("/api/console/conversations")).status_code == 401
    assert (
        await api.get("/api/console/conversations", headers={"Authorization": "Bearer nope"})
    ).status_code == 401
    assert (await api.get("/api/console/metrics", headers=H)).status_code == 200
    assert (await api.get(f"/api/console/metrics?token={TOKEN}")).status_code == 401  # never via URL
    monkeypatch.setattr(get_settings(), "console_token", "")
    assert (await api.get("/api/console/conversations", headers=H)).status_code == 404


async def test_list_filters_and_conversation_view(api):
    events = [
        make_event("C1", "CUSTOMER_NOT_REACHABLE", lang="en", phone="9000000001"),
        make_event("C2", "ADDRESS_ISSUE", lang="hi", phone="9000000002"),
    ]
    c1 = await start(api, events, "C1")
    c2 = await start(api, [events[1]], "C2")
    rows = (await api.get("/api/console/conversations", headers=H)).json()
    assert {r["id"] for r in rows} == {c1, c2}
    only = (await api.get("/api/console/conversations?reason_code=ADDRESS_ISSUE", headers=H)).json()
    assert [r["id"] for r in only] == [c2]
    assert only[0]["last_sender"] == "agent"
    view = (await api.get(f"/api/console/conversations/{c1}", headers=H)).json()
    assert view["reason_code"] == "CUSTOMER_NOT_REACHABLE"
    assert [m["sender"] for m in view["messages"]] == ["agent"]
    assert {"ndr_received", "conversation_started", "message_out"} <= {e["type"] for e in view["timeline"]}


async def test_takeover_silences_the_agent_and_ops_speaks_on_the_same_channel(api):
    cid = await start(api, [make_event("TKO1", phone="9000000003")], "TKO1")
    assert (await api.post(f"/api/console/conversations/{cid}/takeover", headers=H)).json()["taken_over"]
    assert await say(api, cid, "kal shaam") == []  # agent silent, no write
    assert shared_fake().changes("TKO1") == []
    r = await api.post(
        f"/api/console/conversations/{cid}/messages", headers=H, json={"text": "Hi, ops here."}
    )
    assert r.status_code == 200
    chat = (await api.get(f"/api/chat/{cid}")).json()["messages"]
    assert chat[-1] == {**chat[-1], "from": "dellivery", "text": "Hi, ops here."}
    assert chat[-2]["from"] == "customer"
    await api.post(f"/api/console/conversations/{cid}/handback", headers=H)
    assert await say(api, cid, "kal shaam")  # agent answers again
    types = [
        e["type"] for e in (await api.get(f"/api/console/conversations/{cid}", headers=H)).json()["timeline"]
    ]
    assert types.count("takeover_started") == 1 and types.count("takeover_ended") == 1


async def test_ops_cannot_promise_or_message_after_stop(api):
    cid = await start(api, [make_event("P1", phone="9000000004")], "P1")
    url = f"/api/console/conversations/{cid}/messages"
    assert (await api.post(url, headers=H, json={"text": "We'll give you a 20% discount"})).status_code == 422
    assert (await api.post(url, headers=H, json={"text": "आपको रिफंड मिलेगा"})).status_code == 422
    await api.post(f"/api/console/conversations/{cid}/handback", headers=H)
    await say(api, cid, "STOP")
    assert (await api.post(url, headers=H, json={"text": "Hello?"})).status_code == 409


async def test_metrics_follow_the_discovery_definitions(api):
    ok = await start(api, [make_event("M1", phone="9000000005")], "M1")
    await say(api, ok, "kal shaam")
    await say(api, ok, "yes")
    stop = await start(api, [make_event("M2", phone="9000000006")], "M2")
    await say(api, stop, "STOP")
    await start(api, [make_event("M3", phone="9000000007")], "M3")  # contacted, never answered
    m = (await api.get("/api/console/metrics", headers=H)).json()
    assert (m["contacted"], m["responded"], m["resolved"], m["rescued"]) == (3, 2, 1, 1)
    assert m["rescued_pct"] == 33.3 and m["opt_out_pct"] == 33.3 and m["takeover_pct"] == 0
    assert m["median_minutes_to_resolve"] is not None
    assert m["inr_per_rescued"] == 0


async def test_stream_source_and_chat_endpoint(api):
    cid = await start(api, [make_event("S1", phone="9000000008")], "S1")
    events = await timeline_after(0)
    assert any(e.conversation_id == cid and e.type == "message_out" for e in events)
    r = await api.post(f"/api/chat/{cid}/messages", json={"text": "kal shaam"})
    assert r.status_code == 200 and r.json()["messages"]
    assert (await api.get("/api/chat/nope")).status_code == 404


async def test_console_auth_off_opens_the_desk_without_a_token(api, monkeypatch):
    monkeypatch.setattr(get_settings(), "console_token", "")
    monkeypatch.setattr(get_settings(), "console_auth", False)
    assert (await api.get("/api/console/metrics")).status_code == 200
