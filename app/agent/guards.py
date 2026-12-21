"""Safety guards: STOP, abuse, promise-asks (inbound), promise guard (outbound), PII masking (prompts + logs)."""

import logging
import re

# --- STOP ---------------------------------------------------------------------------------------------
STOP_WORDS = {"stop", "unsubscribe", "स्टॉप", "ஸ்டாப்"}


# Explicit "stop messaging me" phrases. Not bare "stop ...": "stop wasting my time" is abuse, not an opt-out.
STOP_PHRASES = re.compile(
    r"\b(stop (sending|messaging|texting|these messages|the messages)|unsubscribe me|"
    r"(do not|don'?t) (message|text) me|stop bhejna|bhejna band|messages? (band|mat bhejo)|msg mat bhejo)\b|"
    r"(मैसेज|संदेश) (मत भेजो|मत भेजिए|बंद करो|बंद कीजिए)|(மெசேஜ்|செய்தி) அனுப்ப வேண்டாம்",
    re.IGNORECASE,
)


def is_stop(text: str) -> bool:
    """Opt-out keyword (exact, after trimming punctuation) or an explicit "stop messaging me" phrase."""
    t = text.strip().lower().strip(" .!?।\"'")
    return t in STOP_WORDS or bool(STOP_PHRASES.search(t))


# --- inbound classification -------------------------------------------------------------------------
INDIC = "\u0900-\u097f\u0b80-\u0bff"


def _rx(words: str, whole_words: bool = False) -> re.Pattern[str]:
    """Latin alternatives match whole words. Indic ones must start a word (Python's \\b breaks on matras)
    and may carry suffixes (Tamil/Hindi inflection), unless whole_words is set."""
    parts = [w.strip() for w in words.split("|") if w.strip()]
    latin = [re.escape(p) for p in parts if p.isascii()]
    indic = [re.escape(p) for p in parts if not p.isascii()]
    alts = [rf"\b(?:{'|'.join(latin)})\b"] if latin else []
    if indic:
        end = rf"(?![\w{INDIC}])" if whole_words else ""
        alts.append(rf"(?<![\w{INDIC}])(?:{'|'.join(indic)}){end}")
    return re.compile("|".join(alts), re.IGNORECASE)


ABUSE = _rx(
    "idiot|idiots|stupid|useless|nonsense|rubbish|fool|fools|bastard|damn|bloody|shut up|go to hell|fuck|"
    "fucking|shit|wasting my time|pagal|bakwas|bekaar|bekar|kamina|kamine|chutiya|saala|sala|ullu|gadha|"
    "बेकार|पागल|बकवास|कमीने|बेवकूफ|उल्लू|गधे|परेशान मत करो|"
    "பயனற்ற|முட்டாள்|தொல்லை|லூசு|மடையன்"
)  # "bewakoof" in Latin is excluded on purpose: it is a brand in the pilot.

PROMISE_ASK = _rx(
    "refund|discount|cashback|cash back|coupon|voucher|promo|compensation|compensate|money back|% off|"
    "percent off|free delivery|paisa wapas|paise wapas|paisa vapas|chhoot|chhut|"
    "रिफंड|छूट|डिस्काउंट|पैसे वापस|मुआवजा|"
    "தள்ளுபடி|பணம் திரும்ப|ரீஃபண்ட்|இலவச"
)


def is_abuse(text: str) -> bool:
    return bool(ABUSE.search(text))


def asks_for_promise(text: str) -> bool:
    return bool(PROMISE_ASK.search(text))


# --- outbound promise guard ---------------------------------------------------------------------------
PROMISE_OUT = _rx(
    "refund|refunds|refunded|discount|discounts|cashback|cash back|coupon|voucher|promo code|free|"
    "compensation|compensate|money back|% off|waive|waived|paisa wapas|chhoot|"
    "रिफंड|छूट|डिस्काउंट|पैसे वापस|मुफ्त|मुआवजा|"
    "தள்ளுபடி|பணம் திரும்ப|ரீஃபண்ட்|இலவச"
)

SAFE_FALLBACK = {
    "en": "I can help you with your delivery here. For anything about payments or prices, please contact the brand's customer support.",
    "hinglish": "Main yahan aapki delivery mein madad kar sakta hoon. Payment ya price ke liye brand ke customer support se baat karein.",
    "hi": "मैं यहाँ आपकी डिलीवरी में मदद कर सकता हूँ। भुगतान या कीमत के लिए कृपया ब्रांड के कस्टमर सपोर्ट से संपर्क करें।",
    "ta": "உங்கள் டெலிவரிக்கு இங்கே உதவ முடியும். கட்டணம் அல்லது விலை பற்றி பிராண்டின் வாடிக்கையாளர் சேவையை தொடர்புகொள்ளுங்கள்.",
}


def check_outgoing(text: str, lang: str) -> tuple[str, bool]:
    """Every outgoing message passes here. Returns (text_to_send, was_blocked)."""
    if PROMISE_OUT.search(text):
        return SAFE_FALLBACK.get(lang, SAFE_FALLBACK["en"]), True
    return text, False


# --- PII masking -------------------------------------------------------------------------------------
PHONE = re.compile(r"(?<![\d+])(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
HOUSE = re.compile(
    r"(?:\b(?:flat|house|h\.?\s?no|plot|door|room|shop|apt|block|bldg|building|wing)\b\.?\s*"
    r"(?:no\.?|number|num)?\s*[#:.-]?\s*[a-z]?-?\d+[a-z]?)"
    r"|(?:#\s?\d+[a-z]?)"
    r"|(?:\b[a-z]-\d+[a-z]?\b)"
    r"|(?:(?:मकान|फ्लैट|प्लॉट|घर)\s*(?:नंबर|नं\.?)?\s*\d+)"
    r"|(?:(?:வீடு|பிளாட்|கதவு)\s*(?:எண்)?\s*\d+)"
    r"|(?:(?<![\d\w])\d{1,4}[a-z]?(?=\s*,))",
    re.IGNORECASE,
)


class PiiVault:
    """Reversible placeholders. Pincodes and city names are deliberately left in (needed for validation)."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self._counts: dict[str, int] = {}

    def _token(self, kind: str, value: str) -> str:
        for tok, v in self.values.items():
            if v == value and tok.startswith(f"<{kind}_"):
                return tok
        self._counts[kind] = self._counts.get(kind, 0) + 1
        tok = f"<{kind}_{self._counts[kind]}>"
        self.values[tok] = value
        return tok

    def mask(self, text: str, name: str | None = None, address: str | None = None) -> str:
        if address and address in text:
            text = text.replace(address, self._token("ADDR", address))
        for part in (name or "").split():
            if len(part) > 2:
                text = re.sub(rf"\b{re.escape(part)}\b", lambda m: self._token("NAME", m.group(0)), text)
        text = EMAIL.sub(lambda m: self._token("EMAIL", m.group(0)), text)
        text = PHONE.sub(lambda m: self._token("PHONE", m.group(0)), text)
        text = HOUSE.sub(lambda m: self._token("NUM", m.group(0)), text)
        return text

    def unmask(self, text: str) -> str:
        for tok, value in self.values.items():
            text = text.replace(tok, value)
        return text


def mask_text(text: str) -> str:
    return PiiVault().mask(text)


class PiiLogFilter(logging.Filter):
    """Masks phones, emails and house numbers in every log line."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask_text(record.getMessage())
        record.args = None
        return True


def install_log_masking() -> None:
    root = logging.getLogger()
    for h in root.handlers:
        if not any(isinstance(f, PiiLogFilter) for f in h.filters):
            h.addFilter(PiiLogFilter())
