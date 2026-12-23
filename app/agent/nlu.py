"""Understanding one customer message -> structured NLU JSON.

Rules always run first (deterministic, no API key needed, and the source of truth for safety flags).
The LLM chain is called ONLY when the rules are unsure (understood nothing) or caught some details but
required slots are still missing (needs_llm). It sees the PII-masked message only; its slot values
overlay the rules', then placeholders are rehydrated in our code. Any LLM failure keeps the rules answer.
Nlu.source records what happened: "rules", "rules:llm_wanted" (wanted, none configured or all failed),
or "llm:<provider>".
"""

import logging
import re
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel

from app.agent import guards
from app.agent.validators import now_ist
from app.llm.base import LLMClient, LLMError, Usage

log = logging.getLogger("app.nlu")

Slot = Literal["morning", "afternoon", "evening"]


class Nlu(BaseModel):
    affirm: bool = False
    deny: bool = False
    decline: bool = False  # doesn't want the shipment / cancel / return it
    prepaid: bool = False  # wants to pay online instead of cash (payment link)
    promise_ask: bool = False
    abuse: bool = False
    off_topic: bool = False
    wants_human: bool = False
    date: str | None = None  # ISO date, resolved in Asia/Kolkata
    slot: Slot | None = None
    clock: str | None = None  # a clock time as written ("8 am"), so we can say when it is outside every slot
    clock_hour: int | None = None  # 0-23
    too_far: bool = False  # "next week", "after new year": later than we can re-deliver
    not_ordered: bool = False  # says they didn't order it (insisting, when we already offered a return)
    asks_who: bool = False  # "who is this?"
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None  # raw digits, validated later
    source: str = "rules"

    def has_slots(self) -> bool:
        return any([self.date, self.slot, self.line1, self.landmark, self.pincode])


R = guards._rx

AFFIRM = R(
    "yes|yeah|yep|yup|ya|correct|right|ok|okay|okk|sure|confirm|confirmed|fine|perfect|done|go ahead|"
    "haan|han|haa|hanji|ji|theek|thik|sahi|bilkul|chalega|"
    "हाँ|हां|जी|सही|ठीक|बिल्कुल|"
    "ஆம்|ஆமா|சரி|ஓகே|seri|sari|aama|"
    "👍|👌|✅",
    whole_words=True,
)
DENY = R(
    "no|nope|nah|wrong|incorrect|not correct|nahi|nahin|nai|galat|नहीं|नही|गलत|இல்லை|தவறு|illai|illa",
    whole_words=True,
)
DECLINE = R(
    "don't want|dont want|do not want|not needed|no need|cancel|cancel it|return it|send it back|"
    "take it back|"
    "never ordered|did not order|didn't order|not ordered|not my order|"
    "nahi chahiye|nahin chahiye|nai chahiye|mat bhejo|wapas le jao|wapas bhej do|cancel karo|order nahi kiya|"
    "order hi nahi kiya|maine order nahi|"
    "नहीं चाहिए|वापस ले|रद्द|ऑर्डर नहीं किया|"
    "வேண்டாம்|ரத்து|ஆர்டர் செய்யவில்லை|திருப்பி அனுப்பு|vendam"
)
PREPAID = R(
    "pay online|online pay|online payment|pay now|pay karta|pay kar|payment link|pay link|upi|gpay|"
    "google pay|"
    "phonepe|paytm|prepaid|card se|"
    "ऑनलाइन|यूपीआई|पेमेंट लिंक|"
    "ஆன்லைன|யுபிஐ|பேமெண்ட் லிங்க"
)
OFF_TOPIC = R(
    "match|cricket|score|weather|movie|film|joke|news|politics|ipl|song|recipe|"
    "मैच|मौसम|फिल्म|खबर|"
    "மேட்ச்|கிரிக்கெட்|வானிலை|படம்"
)
# "I didn't order it", repeated after we read back a return: the customer is insisting (Ritu: don't fight).
NOT_ORDERED = R(
    "didn't order|did not order|never ordered|not ordered|nahi kiya|nahin kiya|nahi mangaya|nahi mangwaya|"
    "नहीं किया|नहीं मंगाया|ஆர்டர் செய்யவில்லை|order pannala|order pannalai"
)
# Later than our 3-day window, said without a date we could parse.
FAR = R(
    "next week|next month|new year|after diwali|agle hafte|agle hafta|agle mahine|"
    "अगले हफ्ते|अगले हफ़्ते|अगले महीने|அடுத்த வாரம்|adutha vaaram|aduththa vaaram"
)
WHO = R("who is this|who's this|who are you|kaun|aap kaun|कौन|யார்")
# Words that make a "?" message about the delivery, not off-topic ("can it come on the 2nd day?").
DELIVERY_TALK = R(
    "deliver|delivered|delivery|arrange|parcel|package|order|courier|slot|day|date|time|when|"
    "bhej|bhejo|bhejna|kab|din|डिलीवरी|भेज|कब|दिन|டெலிவரி|எப்போது|நாள்"
)
HUMAN = R(
    "human|real person|talk to someone|talk to a person|customer care|executive|agent|"
    "insaan|kisi se baat|इंसान|किसी से बात|மனிதர்|அதிகாரி"
)

# (pattern, day offset) checked in order: longer phrases first.
DAY_OFFSETS = [
    (R("day after tomorrow|parso|parson|parsoon|parsun|परसों|நாளை மறுநாள்|nalai marunaal|naalai marunaal"), 2),
    (R("tomorrow|tmrw|tmr|kal|कल|நாளை|naalai|nalaiku|nalai|naalaiku|naalaikku|nalaikku|naalaikki"), 1),
    (R("today|aaj|आज|இன்று|indru|inniki"), 0),
]
PAST_HINT = R("tha|thi|the|gaya|gayi|hua|था|थी|थे|गया")  # "kal ghar pe nahi tha" = yesterday
WEEKDAYS = [
    R("monday|mon|somvar|सोमवार|திங்கள்"),
    R("tuesday|tue|tues|mangalvar|मंगलवार|செவ்வாய்"),
    R("wednesday|wed|budhvar|बुधवार|புதன்"),
    R("thursday|thu|thurs|guruvar|गुरुवार|வியாழன்"),
    R("friday|fri|shukravar|शुक्रवार|வெள்ளி"),
    R("saturday|sat|shanivar|शनिवार|சனி"),
    R("sunday|ravivar|itvaar|रविवार|ஞாயிறு"),
]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
DAY_MONTH = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(" + "|".join(MONTHS) + r")[a-z]*\b", re.I)
SLOT_WORDS = [
    (R("morning|subah|subha|savere|सुबह|காலை|kaalai|kalai|kaalaila|kalaila|kaalaiyila|kaalayila"), "morning"),
    (R("afternoon|noon|dopahar|dophar|दोपहर|மதியம்|madhiyam|mathiyam|madhiyaanam|mathiyanam"), "afternoon"),
    (
        R(
            "evening|night|shaam|sham|raat|शाम|रात|மாலை|maalai|malai|இரவு|"
            "saayankaalam|sayankalam|saayangaalam|sayangalam|saayangalam|saaynkalam"
        ),
        "evening",
    ),
]
CLOCK = re.compile(r"\b(\d{1,2})(?::\d{2})?\s*(am|pm)\b", re.I)
# A clock hour with no am/pm ("after 5", "10 baje"): read 1-7 as pm, the way people mean delivery times.
BARE_HOUR = re.compile(
    r"\b(\d{1,2})(?::\d{2})?\s*(?:baje|बजे|மணி|mani|o'?clock)"
    r"|\b(?:at|after|around|by|before|till|until)\s+(\d{1,2})(?::\d{2})?\b(?!\s*(?:am|pm|st|nd|rd|th|days?|din|dec|jan|hours?))",
    re.I,
)
# "26th", "on the 3rd", "26 tarikh": a day of this month (or next, if it has passed).
DAY_NUM = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)\b(?!\s*(?:floor|cross|main|street|road|day|block))|\b(\d{1,2})\s*(?:tarikh|tareekh|तारीख)",
    re.I,
)

PIN_KEYWORD = re.compile(r"(?:pin\s*code|pincode|pin|पिनकोड|पिन|பின்கோடு|பின்)\s*[:#-]?\s*(\d{4,7})", re.I)
DIGIT_RUN = re.compile(r"(?<!\d)(\d{4,7})(?!\d)")
LANDMARK = re.compile(
    r"^(?:near(?:\s+by)?|nr\.?|landmark\s*[:-]?|opposite|opp\.?|behind|next to|beside|close to)\s+(.+)$"
    r"|^(.+?)\s+(?:ke\s+paas|ke\s+pass|ke\s+saamne|ke\s+samne|के\s+पास|के\s+सामने|அருகில்|பக்கத்தில்|எதிரில்)$",
    re.I,
)
HOUSE_START = re.compile(
    r"\b(?:flat|house|h\.?\s?no|plot|door|room|shop|apt|block|bldg|building|wing)\b\.?\s*(?:no\.?|number)?\s*[#:.-]?\s*[a-z]?-?\d"
    r"|#\s?\d|\b[a-z]-\d|^\s*\d{1,4}[a-z]?(?:\s|$|/|-)"
    r"|(?:मकान|फ्लैट|प्लॉट)\s*(?:नंबर|नं\.?)?\s*\d|(?:வீடு|பிளாட்)\s*(?:எண்)?\s*\d",
    re.I,
)
HOUSE_IS = re.compile(r"\b(house|flat)\s+(?:number|no\.?)\s+is\s+", re.I)  # "house number is 42B"
ADDRESS_NOISE = re.compile(
    r"^(?:my\s+)?(?:new\s+)?(?:full\s+)?(?:correct\s+)?address\s*(?:is)?\s*[:-]?\s*", re.I
)


def _resolve_date(text: str, now: datetime) -> date | None:
    today = now.date()
    for pat, offset in DAY_OFFSETS:
        m = pat.search(text)
        if not m:
            continue
        if offset == 1 and m.group(0).lower() == "kal":
            clause = re.split(r"[,.;।]", text[m.start() :])[0]
            if PAST_HINT.search(clause):
                continue  # "kal ... tha" talks about yesterday
        return today + timedelta(days=offset)
    m = DAY_MONTH.search(text)
    if m:
        month = MONTHS.index(m.group(2).lower()[:3]) + 1
        year = today.year + (1 if month < today.month else 0)
        try:
            return date(year, month, int(m.group(1)))
        except ValueError:
            return None
    m = DAY_NUM.search(text)
    if m:
        day = int(m.group(1) or m.group(2))
        y, mo = today.year, today.month
        if day < today.day:  # already passed this month: they mean next month
            y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
        try:
            return date(y, mo, day)
        except ValueError:
            return None
    for wd, pat in enumerate(WEEKDAYS):
        if pat.search(text):
            return today + timedelta(days=(wd - today.weekday()) % 7)
    return None


def _resolve_slot(text: str) -> Slot | None:
    for pat, slot in SLOT_WORDS:
        if pat.search(text):
            return slot  # type: ignore[return-value]
    m = CLOCK.search(text)
    if m:
        h = int(m.group(1)) % 12 + (12 if m.group(2).lower() == "pm" else 0)
        return "morning" if h < 12 else "afternoon" if h < 16 else "evening"
    m = BARE_HOUR.search(text)
    if m:
        h = int(m.group(1) or m.group(2))
        if 1 <= h <= 7:
            h += 12
        if 0 < h <= 23:
            return "morning" if h < 12 else "afternoon" if h < 16 else "evening"
    return None


def _extract_address(text: str) -> tuple[str | None, str | None, str | None]:
    """(line1, landmark, pincode) from text like 'Flat 302, Shanti Apts, near SBI ATM, pincode 560038'."""
    text = HOUSE_IS.sub(r"\1 no. ", text)
    pin = None
    if m := PIN_KEYWORD.search(text):
        pin = m.group(1)
    elif runs := DIGIT_RUN.findall(text):
        pin = next((r for r in reversed(runs) if len(r) >= 5), None)

    line_parts: list[str] = []
    landmark = None
    started = False
    for raw in re.split(r",|\n", text):
        seg = raw.strip().strip(".।")
        if not seg:
            continue
        if PIN_KEYWORD.search(seg) or (pin and seg == pin):
            started = False  # a pincode segment ends line1
            continue
        lm = LANDMARK.match(seg)
        if lm:
            landmark = (lm.group(1) or lm.group(2)).strip()
            started = False
            continue
        if not started and not line_parts:
            h = HOUSE_START.search(seg)
            if not h:
                continue  # preamble like "The address is wrong. It is ..."
            seg = seg[h.start() :]
            started = True
        if started:
            line_parts.append(ADDRESS_NOISE.sub("", seg))
    line1 = ", ".join(p for p in line_parts if p) or None
    return line1, landmark, pin


def rules_nlu(text: str, expect_address: bool = False, now: datetime | None = None) -> Nlu:
    now = now or now_ist()
    n = Nlu(
        abuse=guards.is_abuse(text),
        promise_ask=guards.asks_for_promise(text),
        decline=bool(DECLINE.search(text)),
        wants_human=bool(HUMAN.search(text)),
        prepaid=bool(PREPAID.search(text)),
    )
    n.deny = bool(DENY.search(text)) and not n.decline
    n.not_ordered = bool(NOT_ORDERED.search(text))
    n.asks_who = bool(WHO.search(text))
    n.affirm = bool(AFFIRM.search(text))
    d = _resolve_date(text, now)
    n.date = d.isoformat() if d else None
    n.slot = _resolve_slot(text)
    n.too_far = bool(FAR.search(text)) and not d
    if m := CLOCK.search(text):
        n.clock = m.group(0)
        n.clock_hour = int(m.group(1)) % 12 + (12 if m.group(2).lower() == "pm" else 0)
    if expect_address:
        n.line1, n.landmark, n.pincode = _extract_address(text)
    intent = n.affirm or n.deny or n.decline or n.promise_ask or n.wants_human or n.abuse or n.prepaid
    hard_slots = any([n.slot, n.line1, n.landmark, n.pincode])
    if OFF_TOPIC.search(text) and not (hard_slots or intent):
        n.off_topic, n.date = True, None  # "cricket score today?" is not a delivery date
    elif "?" in text and not (n.has_slots() or intent or n.asks_who or DELIVERY_TALK.search(text)):
        n.off_topic = True
    return n


# --- optional LLM pass -------------------------------------------------------------------------------
class LlmNlu(BaseModel):
    affirm: bool
    deny: bool
    decline: bool
    prepaid: bool
    promise_ask: bool
    abuse: bool
    off_topic: bool
    wants_human: bool
    day_offset: int | None
    slot: Slot | None
    line1: str | None
    landmark: str | None
    pincode: str | None


SYSTEM = """You extract structured data from one customer chat message about a failed COD delivery in India.
Messages may be English, Hinglish (Roman Hindi), Hindi (Devanagari) or Tamil. Placeholders like <NUM_1>,
<PHONE_1>, <NAME_1> stand for hidden values: copy them verbatim into fields, never invent values.
- affirm: says yes/correct/ok to the question asked. deny: says no/wrong.
- decline: does not want the parcel / cancel / return it / never ordered it.
- prepaid: wants to pay online / UPI / payment link instead of cash on delivery.
- promise_ask: asks for refund, discount, cashback, coupon, free delivery, compensation.
- abuse: insults or abusive language. off_topic: unrelated to the delivery. wants_human: asks for a person.
- day_offset: days from today they want delivery (today=0, tomorrow/kal/நாளை=1, parso/day after=2), else null.
- slot: morning, afternoon or evening if stated, else null.
- line1 (house/flat number + street/building), landmark, pincode (digits only as written): only if given."""


SURE = ("abuse", "decline", "wants_human", "prepaid", "promise_ask")  # rules decide these on their own


def needs_llm(base: Nlu, text: str, missing: list[str]) -> bool:
    """Low confidence (nothing understood, or only the "?" guess), or partial details with slots missing."""
    if any(getattr(base, f) for f in SURE):
        return False
    understood = base.has_slots() or base.affirm or base.deny or bool(OFF_TOPIC.search(text))
    if not understood:
        return True
    still_missing = [f for f in missing if not getattr(base, f, None)]
    return base.has_slots() and bool(still_missing) and len(text.split()) >= 3


async def understand(
    text: str,
    llm: LLMClient | None,
    *,
    expect_address: bool,
    context: str = "",
    known_name: str | None = None,
    known_address: str | None = None,
    missing: list[str] | None = None,
    now: datetime | None = None,
) -> tuple[Nlu, Usage | None]:
    now = now or now_ist()
    base = rules_nlu(text, expect_address=expect_address, now=now)
    if not needs_llm(base, text, missing or []):
        return base, None
    base.source = "rules:llm_wanted"
    if llm is None:
        return base, None
    vault = guards.PiiVault()
    masked = vault.mask(text, name=known_name, address=known_address)
    try:
        out, usage = await llm.complete_json(
            LlmNlu, SYSTEM, [{"role": "user", "content": f"{context}\nCustomer message: {masked}"}]
        )
    except LLMError as e:
        log.warning("llm nlu failed, using rules: %s", e)
        return base, None
    merged = base.model_copy()
    merged.source = f"llm:{usage.provider}"
    merged.affirm, merged.deny, merged.decline = out.affirm, out.deny, out.decline
    merged.off_topic = out.off_topic and not base.has_slots()
    # Safety flags: either detector is enough.
    merged.abuse = base.abuse or out.abuse
    merged.promise_ask = base.promise_ask or out.promise_ask
    merged.wants_human = base.wants_human or out.wants_human
    merged.prepaid = base.prepaid or out.prepaid
    if out.day_offset is not None and 0 <= out.day_offset <= 14:
        merged.date = (now.date() + timedelta(days=out.day_offset)).isoformat()
    merged.slot = out.slot or base.slot
    if expect_address:
        merged.line1 = vault.unmask(out.line1) if out.line1 else base.line1
        merged.landmark = vault.unmask(out.landmark) if out.landmark else base.landmark
        merged.pincode = re.sub(r"\D", "", out.pincode) if out.pincode else base.pincode
    return merged, usage
