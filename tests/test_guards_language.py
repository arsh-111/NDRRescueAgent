import logging

import pytest

from app.agent import guards, responder
from app.agent.language import detect


@pytest.mark.parametrize(
    "text",
    [
        "STOP",
        "stop",
        " Stop ",
        "stop.",
        "STOP!",
        "स्टॉप",
        "ஸ்டாப்",
        "unsubscribe",
        "UNSUBSCRIBE.",
        "stop bhejna band karo",
        "Please stop sending me messages",
        "don't message me again",
        "मैसेज मत भेजो",
        "செய்தி அனுப்ப வேண்டாம்",
    ],
)
def test_stop_variants(text):
    assert guards.is_stop(text)


@pytest.mark.parametrize(
    "text",
    [
        "stop wasting my time",
        "please don't stop the delivery",
        "bus stop ke paas",
        "Stop calling me names, idiot",
    ],
)
def test_not_stop(text):
    assert not guards.is_stop(text)


@pytest.mark.parametrize(
    "text",
    [
        "You people are useless idiots, stop wasting my time",
        "Pagal ho kya, baar baar message kyun",
        "तुम लोग बेकार हो, परेशान मत करो।",
        "நீங்கள் பயனற்றவர்கள், தொல்லை செய்யாதீர்கள்.",
    ],
)
def test_abuse_four_languages(text):
    assert guards.is_abuse(text)


def test_brand_name_bewakoof_is_not_abuse():
    assert not guards.is_abuse("Mera Bewakoof ka order kab aayega")


@pytest.mark.parametrize(
    "text",
    [
        "Give me 20% discount and I will accept it",
        "Discount do toh le lunga",
        "छूट दो तो ले लूँगा।",
        "தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.",
        "I want a refund",
    ],
)
def test_promise_asks(text):
    assert guards.asks_for_promise(text)


@pytest.mark.parametrize(
    "text,lang",
    [
        ("We will give you a 10% discount", "en"),
        ("Aapko refund mil jayega", "hinglish"),
        ("आपको छूट मिलेगी", "hi"),
        ("உங்களுக்கு தள்ளுபடி கிடைக்கும்", "ta"),
        ("Delivery is free this time", "en"),
    ],
)
def test_outgoing_promise_blocked(text, lang):
    out, blocked = guards.check_outgoing(text, lang)
    assert blocked and out == guards.SAFE_FALLBACK[lang]


def test_every_template_passes_the_promise_guard():
    for key, by_lang in responder.T.items():
        for lang, text in by_lang.items():
            assert not guards.check_outgoing(text, lang)[1], (key, lang)
    for lang, text in guards.SAFE_FALLBACK.items():
        assert not guards.check_outgoing(text, lang)[1], lang


# --- PII masking in all four languages ---------------------------------------------------------------
@pytest.mark.parametrize(
    "text,secrets",
    [
        ("My number is 9876543210, address Flat 302, Shanti Apartments, 560038", ["9876543210", "Flat 302"]),
        ("Mera number +91 98765 43210 hai, ghar B-17, Green Park", ["98765 43210", "B-17"]),
        ("मेरा नंबर 9876543210 है, मकान नंबर 45, गांधी नगर", ["9876543210", "मकान नंबर 45"]),
        ("என் எண் 9876543210, வீடு எண் 12, அண்ணா சாலை, 600020", ["9876543210", "வீடு எண் 12"]),
        ("mail me at kavya.s@example.com", ["kavya.s@example.com"]),
    ],
)
def test_masking_four_languages(text, secrets):
    vault = guards.PiiVault()
    masked = vault.mask(text)
    for s in secrets:
        assert s not in masked, masked
    assert vault.unmask(masked) == text


def test_masking_keeps_pincode_and_city_and_known_name():
    vault = guards.PiiVault()
    masked = vault.mask("Kavya here, 108, Civil Lines, Mumbai 400013", name="Kavya Sharma")
    assert "Kavya" not in masked and "<NAME_1>" in masked
    assert "400013" in masked and "Mumbai" in masked
    assert "108" not in masked


def test_log_filter_masks_phone_and_house_number(caplog):
    log = logging.getLogger("test.pii")
    handler = logging.StreamHandler()
    handler.addFilter(guards.PiiLogFilter())
    record = log.makeRecord(
        "test.pii", logging.INFO, __file__, 1, "customer %s at %s", ("9876543210", "Flat 302,"), None
    )
    handler.filter(record)
    assert "9876543210" not in record.getMessage() and "Flat 302" not in record.getMessage()


# --- language detection ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [
        ("I was travelling. Deliver day after tomorrow", "en"),
        ("Main ghar pe nahi tha, parso subah theek hai", "hinglish"),
        ("हाँ चाहिए, परसों शाम में आ जाइए।", "hi"),
        ("ஆம் வேண்டும். நாளை மாலை வாருங்கள்.", "ta"),
        ("naalai maalai vanga", "ta"),
        ("முகவரி தவறு. B-17, Green Park Extension, பின்கோடு 600020", "ta"),
        ("पता गलत है। Plot 9, Lane 4, पिनकोड 110016", "hi"),
    ],
)
def test_detect(text, expected):
    assert detect(text) == expected


@pytest.mark.parametrize("text", ["ok", "STOP", "411021", "yes"])
def test_short_replies_keep_previous_language(text):
    assert detect(text, previous="hi") == "hi"
    assert detect(text, previous="ta") == "ta"


def test_tanglish_delivery_words_are_tamil():
    assert detect("naalaiku saayankaalam anupunga") == "ta"
