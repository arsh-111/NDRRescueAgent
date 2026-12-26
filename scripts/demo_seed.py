"""Fill a deployment with demo conversations for a walkthrough (see docs/demo.md).

    python scripts/demo_seed.py                       # the live deployment
    python scripts/demo_seed.py http://localhost:8000  # a local server (FAKE_TMS_ENABLED + EVAL_HOOKS_ENABLED)

Creates one FakeTMS tenant with 9 failed COD deliveries, plays 7 of them through the agent exactly as a customer
would (via the eval hooks), leaves 2 open for you to chat live, then prints links and what the TMS received.
Needs FAKE_TMS_ENABLED=true and EVAL_HOOKS_ENABLED=true on the target; no API keys.
"""

import sys
import time

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "https://ndr-rescue-agent.onrender.com").rstrip("/")
RUN = time.strftime("%H%M%S")

# awb suffix, reason, courier remark, brand, language, customer turns (None = leave open for the live demo)
CASES = [
    ("EN", "CUSTOMER_NOT_REACHABLE", "Phone switched off, no answer at door", "boAt", "en",
     ["Sorry, I was travelling. Please deliver tomorrow evening", "yes"]),
    ("HG", "COD_NOT_READY", "Customer did not have cash", "Mamaearth", "hinglish",
     ["cash nahi hai abhi, online pay kar dunga", "haan"]),
    ("HI", "ADDRESS_ISSUE", "Address incomplete, house number missing", "Sugar Cosmetics", "hi",
     ["मकान नंबर 42B, शांति अपार्टमेंट, पास में SBI ATM, पिनकोड 400013", "हाँ"]),
    ("TA", "FUTURE_DELIVERY_REQUESTED", "Customer asked to come later", "Lenskart Lite", "ta",
     ["நாளை மாலை கொண்டு வாருங்கள்", "ஆம்"]),
    ("NO", "CUSTOMER_REFUSED", "Customer says not ordered", "boAt", "en",
     ["I never ordered this", "Yes, send it back"]),
    ("ST", "CUSTOMER_NOT_REACHABLE", "Phone switched off, no answer at door", "Mamaearth", "hinglish",
     ["STOP"]),
    ("RF", "CUSTOMER_REFUSED", "Refused at door", "boAt", "en",
     ["The box was late. Give me a discount or refund and I'll take it"]),
    ("LIVE1", "CUSTOMER_NOT_REACHABLE", "Phone switched off, no answer at door", "Wakefit", "en", None),
    ("LIVE2", "CUSTOMER_NOT_REACHABLE", "Phone switched off, no answer at door", "Sugar Cosmetics", "hinglish", None),
]  # fmt: skip


def event(i: int, awb: str, reason: str, remark: str, brand: str, lang: str) -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": brand,
        "reason_code": reason,
        "courier_remark": remark,
        "attempt_no": 1,
        "attempted_at": "2026-12-23T10:00:00Z",
        "payment_mode": "COD",
        "cod_amount": 799,
        "customer": {"name": "Kavya Sharma", "phone": f"98{RUN}{i:02d}", "preferred_language": lang},
        "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"},
        "items": [{"sku": f"SKU{i}", "name": "Order item", "qty": 1}],
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]  # Hindi/Tamil on Windows consoles
    with httpx.Client(base_url=BASE, timeout=60) as c:
        c.get("/healthz").raise_for_status()  # wakes a sleeping free-tier instance
        awbs = [f"DEMO{RUN}{sfx}" for sfx, *_ in CASES]
        events = [event(i, awbs[i], *case[1:5]) for i, case in enumerate(CASES)]
        r = c.post("/fake-tms/_debug/tenants", json={"events": events})
        r.raise_for_status()
        key = r.json()["api_key"]
        links = []
        for awb, (_, reason, _remark, brand, lang, turns) in zip(awbs, CASES, strict=True):
            r = c.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
            r.raise_for_status()
            cid = r.json()["conversation_id"]
            print(f"\n=== {awb}  {reason}  {brand}  {lang}")
            for m in r.json()["messages"]:
                print(f"  agent:    {m['text']}")
            for text in turns or []:
                print(f"  customer: {text}")
                r = c.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
                r.raise_for_status()
                for m in r.json()["messages"]:
                    print(f"  agent:    {m['text']}")
            links.append(
                (awb, "open, chat with it live" if turns is None else "played", f"{BASE}/chat/{cid}")
            )

        print(
            "\n=== What the TMS received (one change per resolved shipment, nothing for STOP or open chats)"
        )
        for w in c.get("/fake-tms/_debug/writes", params={"api_key": key}).json():
            print(f"  {w}")
        print(f"\n=== Console: {BASE}/console")
        for awb, state, url in links:
            print(f"  {awb:<20} {state:<26} {url}")


if __name__ == "__main__":
    main()
