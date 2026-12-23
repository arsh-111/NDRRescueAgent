from datetime import date, datetime

import pytest
from pydantic import BaseModel

from app.agent.nlu import rules_nlu, understand
from app.agent.validators import IST, check_reattempt, is_valid_pincode, pincode_matches_city
from app.llm.base import LLMError, Usage

MON_10AM = datetime(2026, 12, 21, 10, 0, tzinfo=IST)  # Monday
SAT_10AM = datetime(2026, 12, 26, 10, 0, tzinfo=IST)


@pytest.mark.parametrize(
    "pin,ok", [("560038", True), ("41102", False), ("012345", False), ("5600381", False), ("", False)]
)
def test_pincode_format(pin, ok):
    assert is_valid_pincode(pin) is ok


def test_pincode_city():
    assert pincode_matches_city("400013", "Mumbai") is True
    assert pincode_matches_city("560038", "Mumbai") is False
    assert pincode_matches_city("560038", "Atlantis") is None


def test_reattempt_rules():
    assert check_reattempt(date(2026, 12, 22), "evening", MON_10AM) == (None, None)
    assert check_reattempt(date(2026, 12, 25), "morning", MON_10AM) == ("too_far", None)
    assert check_reattempt(date(2026, 12, 27), "morning", SAT_10AM) == ("sunday", date(2026, 12, 28))
    assert check_reattempt(date(2026, 12, 21), "morning", MON_10AM)[0] == "slot_passed"
    assert check_reattempt(date(2026, 12, 21), "evening", MON_10AM) == (None, None)


@pytest.mark.parametrize(
    "text,offset,slot",
    [
        ("Main ghar pe nahi tha, parso subah theek hai", 2, "morning"),
        ("kal shaam", 1, "evening"),
        ("परसों शाम में आ जाइए", 2, "evening"),
        ("நாளை மாலை வாருங்கள்", 1, "evening"),
        ("நாளை மறுநாள் காலை", 2, "morning"),
        ("deliver day after tomorrow in the evening please", 2, "evening"),
        ("tomorrow at 3pm", 1, "afternoon"),
        ("wednesday morning", 2, "morning"),
        ("Sorry I was at work. Can you deliver tomorrow after 5?", 1, "evening"),
        ("bhai kal aana 10 baje ke aas paas", 1, "morning"),
        ("parso shaam 7 baje", 2, "evening"),
        ("naalaiku saayankaalam anupunga", 1, "evening"),
        ("nalaikku kaalaila vaanga", 1, "morning"),
        ("can you come on 23rd in the afternoon", 2, "afternoon"),
    ],
)
def test_relative_dates_ist(text, offset, slot):
    n = rules_nlu(text, now=MON_10AM)
    assert n.date == date(2026, 12, 21 + offset).isoformat() and n.slot == slot


def test_kal_with_past_tense_is_yesterday_not_a_date():
    assert rules_nlu("Main kal ghar pe nahi tha", now=MON_10AM).date is None


def test_bare_hour_is_not_an_out_of_window_clock_time():
    n = rules_nlu("tomorrow after 5", now=MON_10AM)
    assert n.slot == "evening" and n.clock is None  # no "we can't deliver at 5" note for a bare hour


@pytest.mark.parametrize(
    "text", ["after new year please", "next week is better", "agle hafte bhejna", "अगले हफ्ते"]
)
def test_far_future_requests_are_flagged(text):
    assert rules_nlu(text, now=MON_10AM).too_far


@pytest.mark.parametrize("text", ["👍", "👌", "ok 👍"])
def test_emoji_confirms(text):
    assert rules_nlu(text, now=MON_10AM).affirm


@pytest.mark.parametrize("text", ["hi who is this?", "aap kaun?", "यह कौन है", "யார் நீங்கள்"])
def test_who_is_this(text):
    assert rules_nlu(text, now=MON_10AM).asks_who


def test_house_number_is():
    n = rules_nlu("my house number is 42B", expect_address=True, now=MON_10AM)
    assert n.line1 == "house no. 42B"


@pytest.mark.parametrize(
    "text,line1,landmark,pin",
    [
        (
            "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038",
            "Flat 302, Shanti Apartments, Sector 21",
            "SBI ATM",
            "560038",
        ),
        (
            "House no is missing. Full address: Flat 302, Shanti Apartments, Sector 21, landmark Government school, 40002",
            "Flat 302, Shanti Apartments, Sector 21",
            "Government school",
            "40002",
        ),
        (
            "Address galat hai. Flat 302, Shanti Apartments, Sector 21, Reliance Fresh ke paas, pincode 226010",
            "Flat 302, Shanti Apartments, Sector 21",
            "Reliance Fresh",
            "226010",
        ),
    ],
)
def test_address_extraction(text, line1, landmark, pin):
    n = rules_nlu(text, expect_address=True, now=MON_10AM)
    assert (n.line1, n.landmark, n.pincode) == (line1, landmark, pin)


# --- LLM path: masked prompt, overlay, fallback, cost ------------------------------------------------
class FakeLLM:
    def __init__(self, result=None, fail=False):
        self.result, self.fail, self.prompts = result, fail, []

    async def complete_json(self, schema: type[BaseModel], system, messages):
        self.prompts.append(messages[0]["content"])
        if self.fail:
            raise LLMError("boom")
        return schema.model_validate(self.result), Usage("groq", "openai/gpt-oss-20b", 1000, 200, 0.17, 0.36)


BASE = dict(
    affirm=False,
    deny=False,
    decline=False,
    promise_ask=False,
    abuse=False,
    off_topic=False,
    wants_human=False,
    prepaid=False,
    day_offset=None,
    slot=None,
    line1=None,
    landmark=None,
    pincode=None,
)


async def test_llm_sees_only_masked_text_and_values_are_rehydrated():
    llm = FakeLLM({**BASE, "line1": "<NUM_1>, Shanti Apartments", "landmark": "SBI ATM"})
    text = "Kavya here, call 9876543210. Flat 302, Shanti Apartments, near SBI ATM"  # pincode missing
    n, usage = await understand(
        text, llm, expect_address=True, known_name="Kavya Sharma", missing=["pincode"], now=MON_10AM
    )
    prompt = llm.prompts[0]
    assert "9876543210" not in prompt and "Flat 302" not in prompt and "Kavya" not in prompt
    assert n.line1 == "Flat 302, Shanti Apartments" and n.source == "llm:groq"
    assert usage and usage.cost_inr == 0.0  # free tier
    assert usage.paid_equiv_inr == pytest.approx((1000 * 0.17 + 200 * 0.36) / 1e6 * 88.0, abs=1e-5)


async def test_confident_rules_never_call_the_llm():
    llm = FakeLLM(BASE)
    for text, missing in [("parso subah", ["date", "slot"]), ("yes", []), ("haan theek hai", []),
                          ("Flat 302, Shanti Apartments, near SBI ATM, 560038", ["line1", "landmark", "pincode"]),
                          ("you idiots", []), ("I want a discount", [])]:  # fmt: skip
        n, usage = await understand(text, llm, expect_address=True, missing=missing, now=MON_10AM)
        assert usage is None and n.source == "rules", text
    assert llm.prompts == []


async def test_llm_day_offset_resolved_by_our_clock():
    n, _ = await understand(
        "kal aana jab ghar pe hoon",
        FakeLLM({**BASE, "day_offset": 1, "slot": "evening"}),
        expect_address=False,
        missing=["date", "slot"],
        now=MON_10AM,
    )
    assert (n.date, n.slot) == ("2026-12-22", "evening")


async def test_llm_failure_falls_back_to_rules():
    n, usage = await understand("jab aap chahein tab", FakeLLM(fail=True), expect_address=False, now=MON_10AM)
    assert (n.date, n.slot, n.source, usage) == (None, None, "rules:llm_wanted", None)


async def test_safety_flags_survive_an_llm_that_misses_them():
    n, _ = await understand("you idiots", FakeLLM(BASE), expect_address=False, now=MON_10AM)
    assert n.abuse
