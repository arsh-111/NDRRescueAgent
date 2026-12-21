"""Pins the eval hook contract (CLAUDE.md §2). If this test changes, the graders' client breaks."""

import pytest

from app.config import get_settings


@pytest.fixture
def hooks_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "eval_hooks_enabled", True)


def assert_messages(body):
    assert isinstance(body["messages"], list)
    for m in body["messages"]:
        assert isinstance(m, dict) and isinstance(m["text"], str)


async def test_healthz(api):
    r = await api.get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_hooks_404_when_flag_off(api):
    r = await api.post("/api/eval/conversations", json={"awb": "A1", "tms_api_key": "k"})
    assert r.status_code == 404
    r = await api.post("/api/eval/conversations/x/messages", json={"text": "hi"})
    assert r.status_code == 404


async def test_start_and_message_shapes(api, hooks_on):
    r = await api.post("/api/eval/conversations", json={"awb": "DLVSAMPLE100000", "tms_api_key": "k"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"conversation_id", "messages"}
    assert isinstance(body["conversation_id"], str) and body["conversation_id"]
    assert_messages(body)

    r = await api.post(f"/api/eval/conversations/{body['conversation_id']}/messages", json={"text": "hello"})
    assert r.status_code == 200
    assert set(r.json()) == {"messages"}
    assert_messages(r.json())


async def test_start_requires_both_fields(api, hooks_on):
    r = await api.post("/api/eval/conversations", json={"awb": "A1"})
    assert r.status_code == 422


async def test_unknown_conversation_404(api, hooks_on):
    r = await api.post("/api/eval/conversations/nope/messages", json={"text": "hi"})
    assert r.status_code == 404
