"""Pins the eval hook contract (CLAUDE.md §2). If this test changes, the graders' client breaks."""

import pytest

from app.config import get_settings
from app.tms.fake import make_event, shared_fake


def assert_messages(body):
    assert isinstance(body["messages"], list)
    for m in body["messages"]:
        assert set(m) == {"text"} and isinstance(m["text"], str)


@pytest.fixture
def tenant_key():
    return shared_fake().create_tenant([make_event("DLVSAMPLE100000")])


async def test_healthz(api):
    r = await api.get("/healthz")
    assert r.status_code == 200 and r.json()["status"] == "ok" and isinstance(r.json()["llm"], list)


async def test_hooks_404_when_flag_off(api, monkeypatch):
    monkeypatch.setattr(get_settings(), "eval_hooks_enabled", False)
    r = await api.post("/api/eval/conversations", json={"awb": "A1", "tms_api_key": "k"})
    assert r.status_code == 404
    r = await api.post("/api/eval/conversations/x/messages", json={"text": "hi"})
    assert r.status_code == 404


async def test_start_and_message_shapes(api, tenant_key):
    r = await api.post("/api/eval/conversations", json={"awb": "DLVSAMPLE100000", "tms_api_key": tenant_key})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"conversation_id", "messages"}
    assert isinstance(body["conversation_id"], str) and body["conversation_id"]
    assert_messages(body)
    assert len(body["messages"]) == 1

    r = await api.post(f"/api/eval/conversations/{body['conversation_id']}/messages", json={"text": "hello"})
    assert r.status_code == 200
    assert set(r.json()) == {"messages"}
    assert_messages(r.json())


async def test_start_uses_the_key_from_the_body(api, tenant_key):
    other = shared_fake().create_tenant([make_event("OTHER1")])
    r = await api.post("/api/eval/conversations", json={"awb": "DLVSAMPLE100000", "tms_api_key": other})
    assert r.status_code == 404  # that AWB belongs to another tenant


async def test_start_requires_both_fields(api):
    r = await api.post("/api/eval/conversations", json={"awb": "A1"})
    assert r.status_code == 422


async def test_unknown_conversation_404(api):
    r = await api.post("/api/eval/conversations/nope/messages", json={"text": "hi"})
    assert r.status_code == 404
