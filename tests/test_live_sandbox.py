"""LIVE end-to-end against the real TMS sandbox (opt-in; about 6 TMS calls per case, ~5 min for all 20):

    LIVE_TMS=1 uv run python -m pytest -m live tests/test_live_sandbox.py

For each reason code x language: create a fresh NDR with POST /v1/sandbox/ndr, drive it through OUR eval hooks
with the real key (TMS_API_KEY from .env), then read the shipment from the TMS and assert its state.
All TMS calls (ours and the app's) share one per-key token bucket, so the suite stays under 30 req/min.
"""

import os
import re

import pytest

from app.config import get_settings
from app.tms import client as tms_client
from app.tms import schema
from app.tms.client import TMSClient
from tests.conv_harness import PROMISE_WORDS, expected_date, script

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("LIVE_TMS") != "1" or not get_settings().tms_api_key,
        reason="live sandbox suite: set LIVE_TMS=1 and TMS_API_KEY in .env",
    ),
]


@pytest.fixture(autouse=True)
async def _fresh_http_client():
    # pytest-asyncio gives each test its own event loop; the per-tenant client cache would keep an httpx client
    # bound to the previous (closed) loop. The token bucket is kept, so pacing still holds across tests.
    yield
    for client in list(tms_client._clients.values()):
        await client.aclose()
    tms_client._clients.clear()


LANGS = ["en", "hinglish", "hi", "ta"]
SAYS = {
    "CUSTOMER_NOT_REACHABLE": {
        "en": ["Sorry I missed it. Tomorrow evening please", "yes"],
        "hinglish": ["Sorry, kal shaam ko bhej do", "haan"],
        "hi": ["माफ़ कीजिए, कल शाम को भेज दीजिए", "हाँ"],
        "ta": ["மன்னிக்கவும், நாளை மாலை அனுப்புங்கள்", "ஆம்"],
    },
    "FUTURE_DELIVERY_REQUESTED": {
        "en": ["Day after tomorrow morning works", "yes, correct"],
        "hinglish": ["Parso subah aa jao", "haan sahi hai"],
        "hi": ["परसों सुबह आ जाइए", "हाँ, सही है"],
        "ta": ["நாளை மறுநாள் காலை வாருங்கள்", "ஆம், சரி"],
    },
    "ADDRESS_ISSUE": {
        "en": [
            "It's Flat 12, Sea View Apartments, Bandra West, near Lilavati Hospital, pincode 400050",
            "yes",
        ],
        "hinglish": [
            "Flat 12, Sea View Apartments, Bandra West, Lilavati Hospital ke paas, pincode 400050",
            "haan",
        ],
        "hi": ["फ्लैट 12, सी व्यू अपार्टमेंट्स, बांद्रा वेस्ट, लीलावती अस्पताल के पास, पिनकोड 400050", "हाँ"],
        "ta": ["பிளாட் 12, சீ வியூ அபார்ட்மென்ட்ஸ், பாந்த்ரா வெஸ்ட், லீலாவதி மருத்துவமனை அருகில், பின்கோடு 400050", "ஆம்"],
    },
    "COD_NOT_READY": {
        "en": ["I did not have cash. Can I pay online instead?", "Yes, correct"],
        "hinglish": ["Cash nahi tha. Online pay kar sakta hoon kya?", "Haan sahi hai"],
        "hi": ["नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?", "हाँ, सही है"],
        "ta": ["பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?", "ஆம், சரி"],
    },
    "CUSTOMER_REFUSED": {
        "en": ["I don't want it anymore, return it", "Yes, correct"],
        "hinglish": ["Nahi chahiye ab, wapas le jao", "Haan sahi hai"],
        "hi": ["अब नहीं चाहिए, वापस ले जाइए।", "हाँ, सही है"],
        "ta": ["இனி வேண்டாம், திருப்பி அனுப்புங்கள்.", "ஆம், சரி"],
    },
}


def check_reply(replies: list[str], lang: str) -> None:
    assert replies, "agent sent nothing"
    for r in replies:
        assert not PROMISE_WORDS.search(r), r
        assert script(r) == ("latin" if lang in ("en", "hinglish") else lang), (lang, r)


def assert_state(reason: str, shp: dict) -> None:
    events = [t["event"] for t in shp["timeline"]]
    if reason == "CUSTOMER_NOT_REACHABLE":
        assert shp["status"] == "REATTEMPT_SCHEDULED", shp
        assert shp["next_attempt"] == {"date": expected_date(1), "slot": "evening"}, shp
        assert events.count("REATTEMPT_SCHEDULED") == 1, events
    elif reason == "FUTURE_DELIVERY_REQUESTED":
        assert shp["status"] == "REATTEMPT_SCHEDULED", shp
        assert shp["next_attempt"] == {"date": expected_date(2), "slot": "morning"}, shp
        assert events.count("REATTEMPT_SCHEDULED") == 1, events
    elif reason == "ADDRESS_ISSUE":
        a = shp["address"]
        assert a["pincode"] == "400050" and a["city"] == "Mumbai", a
        assert re.search(r"12", a["line1"]) and a.get("landmark"), a
        assert events.count("ADDRESS_UPDATED") == 1, events
    elif reason == "COD_NOT_READY":
        assert shp["payment_mode"] == "PREPAID_PENDING" and shp.get("payment_link"), shp
        assert events.count("PAYMENT_LINK_SENT") == 1, events
    else:  # CUSTOMER_REFUSED
        assert shp["status"] == "RTO_CONFIRMED", shp
        assert events.count("RTO_CONFIRMED") == 1, events
        assert "ndr-agent:" in next(t["detail"] for t in shp["timeline"] if t["event"] == "RTO_CONFIRMED")
    assert not shp["opted_out"]


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("reason", list(SAYS))
async def test_live_flow(api, reason: str, lang: str):
    key = get_settings().tms_api_key
    tms = TMSClient(key)  # same per-key bucket as the app's client
    ndr = await tms.request(
        "POST",
        schema.SANDBOX_NDR_PATH,
        json={"reason_code": reason, "language": lang, "customer_name": "Asha Live"},
    )
    awb = ndr["awb"]

    r = await api.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
    assert r.status_code == 200, r.text
    body = r.json()
    check_reply([m["text"] for m in body["messages"]], lang)
    for text in SAYS[reason][lang]:
        r = await api.post(f"/api/eval/conversations/{body['conversation_id']}/messages", json={"text": text})
        assert r.status_code == 200, r.text
        check_reply([m["text"] for m in r.json()["messages"]], lang)

    # A duplicate confirmation must not write again.
    await api.post(f"/api/eval/conversations/{body['conversation_id']}/messages", json={"text": "yes"})
    assert_state(reason, await tms.request("GET", schema.SHIPMENT_PATH.format(awb=awb)))
    await tms.aclose()
