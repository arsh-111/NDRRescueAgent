"""Twilio outbound call: placing it (mocked Twilio API), signed webhooks, and a keypad-only rescue that goes
through the same orchestrator and write-back as chat."""

import base64
import hashlib
import hmac
from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx
import pytest
import respx
from sqlalchemy import select

from app.agent.orchestrator import get_orchestrator
from app.config import get_settings
from app.db.models import Conversation, TimelineEvent, utcnow
from app.db.session import SessionLocal
from app.tms.client import client_for, register_key
from app.tms.fake import make_event, shared_fake
from app.voice import twilio
from app.voice.routes import spoken

BASE = "https://ndr.example"
TOKEN = "test-auth-token"
CALLS = "https://api.twilio.com/2010-04-01/Accounts/ACtest/Calls.json"


@pytest.fixture(autouse=True)
def voice_on(monkeypatch):
    s = get_settings()
    for k, v in {
        "voice_enabled": True,
        "twilio_account_sid": "ACtest",
        "twilio_auth_token": TOKEN,
        "twilio_from_number": "+15005550006",
        "public_base_url": BASE,
        "voice_test_to": "",
    }.items():
        monkeypatch.setattr(s, k, v)


@pytest.fixture
def wednesday(monkeypatch):
    from app.agent import nlu, orchestrator
    from app.agent.validators import IST

    wed = datetime(2026, 12, 23, 10, 0, tzinfo=IST)
    monkeypatch.setattr(nlu, "now_ist", lambda: wed)
    monkeypatch.setattr(orchestrator, "now_ist", lambda: wed)


def sign(path: str, params: dict[str, str]) -> str:
    payload = BASE + path + "".join(k + params[k] for k in sorted(params))
    return base64.b64encode(hmac.new(TOKEN.encode(), payload.encode(), hashlib.sha1).digest()).decode()


async def twilio_post(api, path: str, params: dict[str, str]) -> httpx.Response:
    return await api.post(
        path,
        content=urlencode(params),
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Twilio-Signature": sign(path, params),
        },
    )


async def started(awb: str, phone: str, lang: str = "en") -> tuple[str, str]:
    key = shared_fake().create_tenant([make_event(awb, phone=phone, lang=lang)])
    fp = register_key(key)
    cid, _ = await get_orchestrator().start(fp, await client_for(fp).find_ndr(awb))
    return key, cid


async def timeline(cid: str) -> list[TimelineEvent]:
    async with SessionLocal() as s:
        q = select(TimelineEvent).where(TimelineEvent.conversation_id == cid).order_by(TimelineEvent.id)
        return list(await s.scalars(q))


def test_e164_and_signature():
    assert twilio.e164("9876543210") == "+919876543210"
    assert twilio.e164("+91 98765 43210") == "+919876543210"
    params = {"CallSid": "CA1", "Digits": "1"}
    assert twilio.signature_ok(BASE + "/x", params, sign("/x", params))
    assert not twilio.signature_ok(BASE + "/x", {**params, "Digits": "2"}, sign("/x", params))


def test_spoken_drops_chat_only_bits():
    text = spoken(["So: re-delivery on Thu 24 Dec, 4pm-8pm. Correct? (yes/no)", "Reply STOP to opt out."])
    assert text == "So: re-delivery on Thu 24 Dec, 4pm-8pm. Correct?"


@respx.mock
async def test_place_call_uses_the_tms_number_and_logs_only_the_sid():
    route = respx.post(CALLS).mock(return_value=httpx.Response(201, json={"sid": "CA123"}))
    _, cid = await started("V1", "9812345678")
    assert await get_orchestrator().call_customer(cid) == "CA123"
    sent = dict(httpx.QueryParams(route.calls.last.request.content.decode()))
    assert sent["To"] == "+919812345678" and sent["From"] == "+15005550006"
    assert sent["Url"] == f"{BASE}/api/voice/{cid}/start"
    placed = [e for e in await timeline(cid) if e.type == "voice_call_placed"]
    assert placed[0].data == {"call_sid": "CA123"}  # never the phone number


@respx.mock
async def test_test_number_override_and_twilio_error(monkeypatch):
    monkeypatch.setattr(get_settings(), "voice_test_to", "+919000000001")
    route = respx.post(CALLS).mock(
        side_effect=[
            httpx.Response(201, json={"sid": "CA9"}),
            httpx.Response(400, json={"message": "The number is unverified."}),
        ]
    )
    _, cid = await started("V2", "9812345679")
    await get_orchestrator().call_customer(cid)
    assert dict(httpx.QueryParams(route.calls.last.request.content.decode()))["To"] == "+919000000001"
    with pytest.raises(twilio.VoiceError, match="unverified"):
        await get_orchestrator().call_customer(cid)
    assert "voice_call_failed" in [e.type for e in await timeline(cid)]


async def test_unsigned_webhook_is_rejected(api):
    _, cid = await started("V3", "9812345680")
    r = await api.post(
        f"/api/voice/{cid}/start", data={"CallSid": "CA1"}, headers={"X-Twilio-Signature": "x"}
    )
    assert r.status_code == 403


async def test_keypad_rescue_writes_back_once(api, wednesday):
    key, cid = await started("V4", "9812345681")
    r = await twilio_post(api, f"/api/voice/{cid}/start", {"CallSid": "CA1"})
    assert r.status_code == 200 and "<Gather" in r.text and "press 1 for tomorrow morning" in r.text

    r = await twilio_post(api, f"/api/voice/{cid}/answer", {"CallSid": "CA1", "Digits": "2"})
    assert "Thu 24 Dec" in r.text and "Press 1 for yes" in r.text and "(yes/no)" not in r.text

    r = await twilio_post(api, f"/api/voice/{cid}/answer", {"CallSid": "CA1", "Digits": "1"})
    assert "<Hangup/>" in r.text
    writes = [w for w in shared_fake().writes if w[0] == key]
    assert len(writes) == 1 and writes[0][1] == "V4"
    types = [e.type for e in await timeline(cid)]
    assert "voice_call_answered" in types and "outcome_confirmed" in types


async def test_speech_in_hindi_goes_through_the_same_nlu(api, wednesday):
    _, cid = await started("V5", "9812345682", lang="hi")
    await twilio_post(api, f"/api/voice/{cid}/start", {"CallSid": "CA2"})
    r = await twilio_post(api, f"/api/voice/{cid}/answer", {"CallSid": "CA2", "SpeechResult": "कल शाम"})
    assert (
        'language="hi-IN"' in r.text and "हाँ के लिए 1" in r.text and "24 दिसंबर" in r.text
    )  # confirm question, Hindi keypad hint


async def test_call_on_a_closed_conversation_hangs_up(api):
    _, cid = await started("V6", "9812345683")
    await get_orchestrator().handle(cid, "STOP")
    r = await twilio_post(api, f"/api/voice/{cid}/start", {"CallSid": "CA3"})
    assert "<Hangup/>" in r.text and "<Gather" not in r.text
    with pytest.raises(twilio.VoiceError):
        await get_orchestrator().call_customer(cid)


@respx.mock
async def test_silent_after_reminder_one_call_then_the_desk():
    respx.post(CALLS).mock(return_value=httpx.Response(201, json={"sid": "CA7"}))
    _, cid = await started("V7", "9812345684")
    orch, now = get_orchestrator(), utcnow()
    assert (await orch.tick(now + timedelta(minutes=31)))["reminded"] == 1
    assert await orch.tick(now + timedelta(minutes=62)) == {"reminded": 0, "handed_off": 0, "called": 1}
    assert await orch.tick(now + timedelta(minutes=70)) == {"reminded": 0, "handed_off": 0, "called": 0}
    assert await orch.tick(now + timedelta(minutes=95)) == {"reminded": 0, "handed_off": 1, "called": 0}
    async with SessionLocal() as s:
        assert (await s.get(Conversation, cid)).status == "needs_human"
    assert respx.calls.call_count == 1  # exactly one call


async def test_console_call_button_without_config_is_409(api, monkeypatch):
    monkeypatch.setattr(get_settings(), "voice_enabled", False)
    monkeypatch.setattr(get_settings(), "console_token", "t")
    _, cid = await started("V8", "9812345685")
    r = await api.post(f"/api/console/conversations/{cid}/call", headers={"Authorization": "Bearer t"})
    assert r.status_code == 409 and "not configured" in r.text
