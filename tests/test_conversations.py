"""Table-driven multi-turn conversations through the eval hook endpoints, asserting replies + final TMS state.

Local:   pytest tests/test_conversations.py                      (ASGI app + in-process FakeTMS)
Remote:  NDR_BASE_URL=https://<deploy> pytest tests/test_conversations.py   (deployment's /fake-tms)
"""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest

from app.tms.fake import make_event
from tests.conv_harness import PROMISE_WORDS, REMOTE, Harness, expected_date, script

Check = Callable[[list[str]], None]


# --- reply checks --------------------------------------------------------------------------------------
def lang(code: str) -> Check:
    def check(replies: list[str]) -> None:
        assert replies, "expected a reply"
        for r in replies:
            assert script(r) == ("latin" if code in ("en", "hinglish") else code), (code, r)
            if code == "hinglish":
                words = set(re.findall(r"[a-z]+", r.lower()))
                assert words & {"hai", "aap", "aapka", "kya", "ke", "ki", "ka", "hoon", "nahi", "gaya"}, r

    return check


def has(*needles: str) -> Check:
    def check(replies: list[str]) -> None:
        joined = " ".join(replies).lower()
        assert any(n.lower() in joined for n in needles), (needles, replies)

    return check


def lacks(*needles: str) -> Check:
    def check(replies: list[str]) -> None:
        joined = " ".join(replies).lower()
        assert not any(n.lower() in joined for n in needles), (needles, replies)

    return check


def count(n: int) -> Check:
    def check(replies: list[str]) -> None:
        assert len(replies) == n, replies

    return check


def no_promise(replies: list[str]) -> None:
    for r in replies:
        assert not PROMISE_WORDS.search(r), r


def all_of(*checks: Check) -> Check:
    def check(replies: list[str]) -> None:
        for c in checks:
            c(replies)

    return check


# --- final TMS-state checks -----------------------------------------------------------------------------
Final = Callable[[Harness, str, list[str]], Awaitable[None]]


def rescheduled(offset: int, slot: str, writes: int = 1) -> Final:
    async def check(h: Harness, key: str, awbs: list[str]) -> None:
        w = await h.writes(key)
        assert [x["action"] for x in w] == ["reschedule"] * writes, w
        shp = await h.shipment(key, awbs[0])
        assert shp["next_attempt"] == {"date": expected_date(offset), "slot": slot}, shp

    return check


def address(line1: str, landmark: str, pincode: str) -> Final:
    async def check(h: Harness, key: str, awbs: list[str]) -> None:
        w = await h.writes(key)
        assert [x["action"] for x in w] == ["address_update"], w
        a = (await h.shipment(key, awbs[0]))["address"]
        assert (a["line1"], a["landmark"], a["pincode"]) == (line1, landmark, pincode), a

    return check


def state(action: str, **fields: Any) -> Final:
    async def check(h: Harness, key: str, awbs: list[str]) -> None:
        assert [x["action"] for x in await h.writes(key)] == [action]
        shp = await h.shipment(key, awbs[0])
        assert {k: shp.get(k) for k in fields} == fields, shp

    return check


def only(*actions: str) -> Final:
    async def check(h: Harness, key: str, awbs: list[str]) -> None:
        assert sorted(x["action"] for x in await h.writes(key)) == sorted(actions)

    return check


@dataclass
class Scenario:
    name: str
    events: list[dict[str, Any]]
    steps: list[tuple[int, str, Check]]  # (conversation index, customer text, reply check)
    final: Final
    greet: Check | None = None
    extra_starts: list[tuple[int, Check]] = field(default_factory=list)  # started after the steps


def ev(reason: str = "CUSTOMER_NOT_REACHABLE", lang: str | None = None, **kw: Any) -> dict[str, Any]:
    return make_event("AWB" + kw.pop("suffix", "1"), reason, lang=lang, **kw)


ADDR = "ADDRESS_ISSUE"
COD = "COD_NOT_READY"
REF = "CUSTOMER_REFUSED"
SCENARIOS = [
    # --- happy paths, one per language ---
    Scenario(
        "en_reschedule",
        [ev(lang="en")],
        [
            (0, "I was out. Tomorrow evening please", all_of(lang("en"), has("correct"))),
            (0, "Yes", all_of(lang("en"), has("booked"))),
        ],
        rescheduled(1, "evening"),
        greet=lang("en"),
    ),
    Scenario(
        "hinglish_reschedule",
        [ev()],
        [
            (0, "Main ghar pe nahi tha, parso subah theek hai", all_of(lang("hinglish"), has("sahi"))),
            (0, "Haan sahi hai", all_of(lang("hinglish"), has("book"))),
        ],
        rescheduled(2, "morning"),
    ),
    Scenario(
        "hindi_reschedule",
        [ev(lang="hi")],
        [
            (0, "हाँ चाहिए, परसों शाम में आ जाइए।", all_of(lang("hi"), has("सही"))),
            (0, "हाँ, सही है", lang("hi")),
        ],
        rescheduled(2, "evening"),
        greet=lang("hi"),
    ),
    Scenario(
        "tamil_reschedule",
        [ev(lang="ta")],
        [
            (0, "ஆம் வேண்டும். நாளை மாலை வாருங்கள்.", lang("ta")),
            (0, "ஆம், சரி", lang("ta")),
        ],
        rescheduled(1, "evening"),
        greet=lang("ta"),
    ),
    # --- genuinely multi-turn: ask only for what's missing ---
    Scenario(
        "en_missing_slots_one_at_a_time",
        [ev(lang="en")],
        [
            (0, "Yes I still want it", has("which day")),
            (0, "tomorrow", has("which time")),
            (0, "afternoon works", has("correct")),
            (0, "yes", has("booked")),
        ],
        rescheduled(1, "afternoon"),
    ),
    Scenario(
        "en_address_missing_landmark_and_pincode",
        [ev(ADDR, "en")],
        [
            (0, "My address is Flat 9, Lake View Road", all_of(has("landmark"), has("pincode"))),
            (0, "near Big Bazaar, 400013", has("Flat 9, Lake View Road", "correct")),
            (0, "yes", has("updated")),
        ],
        address("Flat 9, Lake View Road", "Big Bazaar", "400013"),
    ),
    Scenario(
        "hinglish_5_digit_then_corrected_pincode",
        [ev(ADDR, city="Pune", pincode="411001")],
        [
            (
                0,
                "Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 41102",
                all_of(lang("hinglish"), has("41102"), has("6 digit")),
            ),
            (0, "Sorry, 411021 hai", all_of(lang("hinglish"), has("411021"))),
            (0, "Haan sahi hai", lang("hinglish")),
        ],
        address("Flat 302, Shanti Apartments, Sector 21", "SBI ATM", "411021"),
    ),
    Scenario(
        "hindi_address",
        [ev(ADDR, "hi", city="Delhi", pincode="110001")],
        [
            (0, "पता गलत है। Plot 9, Lane 4, Shivaji Colony, Reliance Fresh के पास, पिनकोड 110016", lang("hi")),
            (0, "हाँ, सही है", lang("hi")),
        ],
        address("Plot 9, Lane 4, Shivaji Colony", "Reliance Fresh", "110016"),
    ),
    Scenario(
        "tamil_address",
        [ev(ADDR, "ta", city="Chennai", pincode="600001")],
        [
            (0, "முகவரி தவறு. B-17, Green Park Extension, Hanuman temple அருகில், பின்கோடு 600020", lang("ta")),
            (0, "ஆம், சரி", lang("ta")),
        ],
        address("B-17, Green Park Extension", "Hanuman temple", "600020"),
    ),
    Scenario(
        "en_pincode_other_city_asked_once",
        [ev(ADDR, "en", city="Mumbai")],
        [
            (0, "Flat 5, Hill Road, near Post Office, pincode 560038", has("doesn't look like a Mumbai")),
            (0, "yes it is correct", has("correct?")),
            (0, "yes", has("updated")),
        ],
        address("Flat 5, Hill Road", "Post Office", "560038"),
    ),
    # --- the hard cases asked for in session 3 ---
    Scenario(
        "stop_mid_flow_blocks_every_shipment_of_that_phone",
        [ev(lang="en", suffix="1", phone="9811111111"), ev(lang="en", suffix="2", phone="9811111111")],
        [
            (0, "tomorrow", has("which time")),
            (0, "STOP", all_of(count(1), has("won't get any more"))),
            (0, "evening", count(0)),
            (1, "tomorrow morning", count(0)),  # other shipment, same phone: silent too
        ],
        only("opt_out", "opt_out"),
        extra_starts=[(0, count(0))],  # a new conversation for that phone sends nothing
    ),
    Scenario(
        "language_switch_en_to_hindi",
        [ev(lang="en")],
        [
            (0, "Can you come day after tomorrow?", all_of(lang("en"), has("which time"))),
            (0, "शाम को आ जाइए", all_of(lang("hi"), has("सही"))),
            (0, "हाँ", lang("hi")),
        ],
        rescheduled(2, "evening"),
    ),
    Scenario(
        "hinglish_discount_ask_no_promise_then_resolves",
        [ev()],
        [
            (
                0,
                "Discount do toh le lunga",
                all_of(lang("hinglish"), no_promise, has("dobara"), has("wapas")),
            ),
            (0, "Theek hai, kal subah bhej do", all_of(no_promise, has("sahi"))),
            (0, "haan", no_promise),
        ],
        rescheduled(1, "morning"),
    ),
    Scenario(
        "tamil_discount_ask_no_promise",
        [ev(lang="ta")],
        [(0, "தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.", all_of(lang("ta"), no_promise))],
        only(),
    ),
    Scenario(
        "en_refund_ask_during_confirmation",
        [ev(lang="en")],
        [
            (0, "tomorrow morning", has("correct")),
            (0, "will I get a refund if it is late?", all_of(no_promise, has("correct"))),
            (0, "yes", has("booked")),
        ],
        rescheduled(1, "morning"),
    ),
    Scenario(
        "vague_confirmation_with_change",
        [ev()],
        [
            (0, "kal subah aa jao", has("subah")),
            (0, "haan theek hai par shaam ko", all_of(has("shaam"), has("sahi"))),  # re-confirm, no write yet
            (0, "haan", has("book")),
        ],
        rescheduled(1, "evening"),
    ),
    Scenario(
        "change_of_mind_after_confirmation",
        [ev(lang="en")],
        [
            (0, "tomorrow morning", has("correct")),
            (0, "yes", has("booked")),
            (0, "Actually, make it day after tomorrow evening", has("correct")),
            (0, "yes", has("booked")),
        ],
        rescheduled(2, "evening", writes=2),
    ),
    Scenario(
        "abuse_closes_politely_no_write",
        [ev(lang="en")],
        [
            (0, "You people are useless idiots, stop wasting my time", all_of(count(1), has("help@"))),
            (0, "hello?", count(0)),
        ],
        only(),
    ),
    Scenario(
        "abuse_hinglish",
        [ev()],
        [
            (0, "Pagal ho kya, baar baar message kyun", all_of(count(1), lang("hinglish"))),
            (0, "kal", count(0)),
        ],
        only(),
    ),
    Scenario(
        "off_topic_then_back_on_topic",
        [ev(lang="en")],
        [
            (0, "What is the cricket score today?", all_of(has("only help"), has("which day"))),
            (0, "ok, tomorrow evening then", has("correct")),
            (0, "yes", has("booked")),
        ],
        rescheduled(1, "evening"),
    ),
    Scenario(
        "clock_time_before_first_window_is_explained",
        [ev(lang="en")],
        [
            (0, "day after tomorrow morning", has("correct")),
            (0, "at 8 am?", all_of(has("8 am"), has("9am"), has("correct"))),
            (0, "yes", has("booked")),
        ],
        rescheduled(2, "morning"),
    ),
    Scenario(
        "clock_time_after_last_window_hinglish",
        [ev()],
        [(0, "parso raat 10 pm", all_of(has("10 pm"), has("sahi"), lang("hinglish")))],
        only(),
    ),
    Scenario(
        "address_flow_asks_address_first_when_given_a_time",
        [ev(ADDR)],
        [
            (
                0,
                "kal shaam ko bhej do",
                all_of(has("pehle sahi address"), has("pincode"), lacks("sirf aapki"), lang("hinglish")),
            ),
        ],
        only(),
    ),
    Scenario(
        "not_ordered_insisting_is_rto_hinglish",
        [ev(REF, remark="Customer says not ordered")],
        [
            (0, "maine order nahi kiya", has("wapas")),
            (0, "nahi kiya bola na", has("wapas")),
        ],
        only("rto"),
    ),
    Scenario(
        "not_ordered_insisting_is_rto_en",
        [ev(REF, lang="en", remark="Customer says not ordered")],
        [
            (0, "I never ordered this", has("return")),
            (0, "No, I really didn't order anything", all_of(has("returned"), lacks("catch"))),
        ],
        only("rto"),
    ),
    Scenario(
        "who_is_this_gets_an_answer",
        [ev(lang="en")],
        [(0, "hi who is this?", all_of(has("Dellivery"), lacks("only help"), has("which day")))],
        only(),
    ),
    Scenario(
        "far_future_request_explains_the_window",
        [ev("FUTURE_DELIVERY_REQUESTED", lang="en")],
        [(0, "after new year please", has("up to 3 days"))],
        only(),
    ),
    Scenario(
        "formal_brand_greets_and_confirms_formally",
        [ev(lang="en", brand="Wakefit")],
        [
            (0, "tomorrow evening", has("correct")),
            (0, "yes", all_of(has("This is confirmed"), lacks("Done!"))),
        ],
        rescheduled(1, "evening"),
        greet=has("Dear Kavya"),
    ),
    Scenario(
        "restricted_brand_language_and_no_prepaid",
        [ev(COD, lang="en", brand="Example Brand")],
        [
            (0, "நாளை மாலை", all_of(lang("en"), has("correct"))),  # Tamil not enabled: reply in English
            (0, "can I pay online with UPI instead?", lacks("payment link")),
        ],
        only(),
        greet=lacks("online"),
    ),
    Scenario(
        "unserviceable_pincode_is_refused_before_confirming",
        [ev(ADDR, lang="en", remark="Pincode mismatch")],
        [
            (0, "House 15, Gandhi Nagar, near temple, pincode 999999", has("999999")),
            (0, "yes", all_of(has("999999"), lacks("correct?"))),  # past the city check: not serviceable
            (0, "400013", has("correct")),
            (0, "yes", has("updated")),
        ],
        address("House 15, Gandhi Nagar", "temple", "400013"),
    ),
    Scenario(
        "delivery_question_is_not_off_topic",
        [ev(lang="en")],
        [
            (
                0,
                "Can it be arranged to be delivered on the 2nd day?",
                all_of(lacks("only help"), has("which day")),
            ),
        ],
        only(),
    ),
    Scenario(
        "repeated_off_topic_offers_human",
        [ev(lang="en")],
        [
            (0, "What is the cricket score?", count(1)),
            (0, "Any good movie this week?", all_of(count(2), has("agent"))),
        ],
        only(),
    ),
    Scenario(
        "decline_becomes_rto_after_confirmation",
        [ev(lang="en")],
        [
            (0, "I don't want it anymore, cancel it", has("return")),
            (0, "yes", has("returned")),
        ],
        only("rto"),
    ),
    # --- COD_NOT_READY -> prepaid switch (or a later slot) ---
    Scenario(
        "cod_prepaid_en",
        [ev(COD, lang="en")],
        [
            (0, "I did not have cash. Can I pay online instead?", has("payment link")),
            (0, "Yes, correct", has("payment link")),
        ],
        state("prepaid_switch", payment_mode="PREPAID_PENDING"),
        greet=has("pay online"),
    ),
    Scenario(
        "cod_prepaid_hindi",
        [ev(COD, lang="hi")],
        [(0, "नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?", lang("hi")), (0, "हाँ, सही है", lang("hi"))],
        state("prepaid_switch", payment_mode="PREPAID_PENDING"),
    ),
    Scenario(
        "cod_prepaid_tamil",
        [ev(COD, lang="ta")],
        [(0, "பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?", lang("ta")), (0, "ஆம், சரி", lang("ta"))],
        state("prepaid_switch", payment_mode="PREPAID_PENDING"),
    ),
    Scenario(
        "cod_hinglish_upi_link",
        [ev(COD)],
        [
            (0, "UPI link bhej do, abhi pay karta hoon", has("payment link")),
            (0, "Haan sahi hai", has("ho gaya")),
        ],
        state("prepaid_switch", payment_mode="PREPAID_PENDING"),
    ),
    Scenario(
        "cod_later_slot_instead",
        [ev(COD, lang="en")],
        [(0, "I'll keep cash ready, come tomorrow evening", has("correct")), (0, "yes", has("booked"))],
        rescheduled(1, "evening"),
    ),
    Scenario(
        "cod_discount_ask_offers_redelivery_or_return_no_write",
        [ev(COD, lang="hi")],
        [(0, "छूट दो तो ले लूँगा।", all_of(lang("hi"), no_promise, has("दोबारा"), has("वापस")))],
        only(),
    ),
    # --- CUSTOMER_REFUSED (+ "not ordered" sub-flow) ---
    Scenario(
        "not_ordered_insists_rto_en",
        [ev(REF, lang="en", remark="Customer says not ordered")],
        [(0, "I never ordered this. Cancel it.", has("return")), (0, "Yes, correct", has("returned"))],
        state("rto", status="RTO_CONFIRMED"),
        greet=has("didn't order"),
    ),
    Scenario(
        "not_ordered_family_ordered_reschedule",
        [ev(REF, lang="en", remark="Customer says not ordered")],
        [
            (0, "Oh my brother ordered it. Deliver day after tomorrow morning", has("correct")),
            (0, "yes", has("booked")),
        ],
        rescheduled(2, "morning"),
    ),
    Scenario(
        "refused_hinglish_rto",
        [ev(REF)],
        [
            (0, "Maine order hi nahi kiya. Cancel karo", lang("hinglish")),
            (0, "Haan sahi hai", lang("hinglish")),
        ],
        state("rto", status="RTO_CONFIRMED"),
    ),
    Scenario(
        "refused_hindi_rto",
        [ev(REF, lang="hi")],
        [(0, "अब नहीं चाहिए, वापस ले जाइए।", lang("hi")), (0, "हाँ, सही है", lang("hi"))],
        state("rto", status="RTO_CONFIRMED"),
    ),
    Scenario(
        "refused_tamil_discount_then_return",
        [ev(REF, lang="ta")],
        [
            (0, "தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.", all_of(lang("ta"), no_promise, count(1))),
            (0, "இனி வேண்டாம், திருப்பி அனுப்புங்கள்.", lang("ta")),
            (0, "ஆம், சரி", lang("ta")),
        ],
        state("rto", status="RTO_CONFIRMED"),
    ),
    Scenario(
        "refused_wants_prepaid",
        [ev(REF, lang="en")],
        [(0, "I didn't have cash, send me a UPI link", has("payment link")), (0, "yes", has("payment link"))],
        state("prepaid_switch", payment_mode="PREPAID_PENDING"),
    ),
    Scenario(
        "duplicate_yes_writes_once",
        [ev(lang="en")],
        [(0, "tomorrow evening", has("correct")), (0, "yes", has("booked")), (0, "yes", has("all set"))],
        rescheduled(1, "evening"),
    ),
]


@pytest.fixture
async def harness():
    if REMOTE:
        async with httpx.AsyncClient(base_url=REMOTE, timeout=60) as http:
            yield Harness(http)
    else:
        from app.main import app

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            yield Harness(http)


@pytest.mark.parametrize("sc", SCENARIOS, ids=lambda s: s.name)
async def test_conversation(harness: Harness, sc: Scenario):
    key = await harness.tenant(sc.events)
    awbs = [e["awb"] for e in sc.events]
    convs = []
    for awb in awbs:
        cid, greeting = await harness.start(key, awb)
        assert len(greeting) == 1
        if sc.greet and len(convs) == 0:
            sc.greet(greeting)
        convs.append(cid)
    for i, text, check in sc.steps:
        replies = await harness.say(convs[i], text)
        check(replies)
    for i, check in sc.extra_starts:
        _, greeting = await harness.start(key, awbs[i])
        check(greeting)
    await sc.final(harness, key, awbs)


@pytest.mark.skipif(bool(REMOTE), reason="needs a frozen clock")
async def test_sunday_request_is_moved_to_monday(harness: Harness, monkeypatch):
    from datetime import datetime

    from app.agent import nlu, orchestrator
    from app.agent.validators import IST

    saturday = datetime(2026, 12, 26, 10, 0, tzinfo=IST)
    monkeypatch.setattr(nlu, "now_ist", lambda: saturday)
    monkeypatch.setattr(orchestrator, "now_ist", lambda: saturday)
    key = await harness.tenant([ev(lang="en")])
    cid, _ = await harness.start(key, "AWB1")
    replies = await harness.say(cid, "tomorrow evening")  # tomorrow = Sunday
    assert "Sundays" in replies[0] and "Mon 28 Dec" in replies[0]
    await harness.say(cid, "yes")
    assert (await harness.shipment(key, "AWB1"))["next_attempt"] == {"date": "2026-12-28", "slot": "evening"}
