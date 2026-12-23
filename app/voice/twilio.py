"""Twilio voice: place an outbound call, check webhook signatures, build TwiML. Plain httpx, no SDK."""

import base64
import hashlib
import hmac
import re
from xml.sax.saxutils import escape, quoteattr

import httpx

from app.config import get_settings, public_url

API = "https://api.twilio.com/2010-04-01"


class VoiceError(Exception):
    pass


def ready() -> bool:
    s = get_settings()
    return bool(
        s.voice_enabled
        and s.twilio_account_sid
        and s.twilio_auth_token
        and s.twilio_from_number
        and public_url()
    )


def e164(phone: str) -> str:
    """Indian numbers as the TMS stores them ("9876543210", "+91 98765 43210") -> "+919876543210"."""
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 10:
        return "+91" + digits
    if len(digits) == 12 and digits.startswith("91"):
        return "+" + digits
    return "+" + digits


async def place_call(to: str, conversation_id: str, transport: httpx.AsyncBaseTransport | None = None) -> str:
    """Starts the call; Twilio then fetches /api/voice/<id>/start for what to say. Returns the call SID."""
    s = get_settings()
    base = f"{public_url()}/api/voice/{conversation_id}"
    async with httpx.AsyncClient(transport=transport, timeout=15) as c:
        r = await c.post(
            f"{API}/Accounts/{s.twilio_account_sid}/Calls.json",
            auth=(s.twilio_account_sid, s.twilio_auth_token),
            data={
                "To": e164(s.voice_test_to or to),
                "From": s.twilio_from_number,
                "Url": f"{base}/start",
                "Method": "POST",
                "StatusCallback": f"{base}/status",
                "StatusCallbackMethod": "POST",
                "Timeout": "25",
            },
        )
    if r.status_code >= 300:
        # Twilio's error body names the problem (unverified number on a trial, bad From); no secrets in it.
        raise VoiceError(f"twilio {r.status_code}: {r.json().get('message', r.text)[:200]}")
    return str(r.json()["sid"])


def signature_ok(url: str, params: dict[str, str], signature: str) -> bool:
    """Twilio signs base64(HMAC-SHA1(auth token, URL + every POST param name and value, sorted by name))."""
    payload = url + "".join(k + params[k] for k in sorted(params))
    digest = hmac.new(get_settings().twilio_auth_token.encode(), payload.encode(), hashlib.sha1).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), signature)


# --- TwiML ------------------------------------------------------------------------------------------------
# Indian voices and speech recognition. Hinglish is read by the Indian English voice (it's Roman script) and
# heard as Hindi, so the customer can answer in either.
VOICE = {
    "en": ("Google.en-IN-Standard-A", "en-IN"),
    "hinglish": ("Google.en-IN-Standard-A", "hi-IN"),
    "hi": ("Google.hi-IN-Standard-A", "hi-IN"),
    "ta": ("Google.ta-IN-Standard-A", "ta-IN"),
}


def say(text: str, lang: str) -> str:
    voice, locale = VOICE[lang]
    return f"<Say voice={quoteattr(voice)} language={quoteattr(locale)}>{escape(text)}</Say>"


def gather(prompt: str, lang: str, action: str, digits: int = 1) -> str:
    _, locale = VOICE[lang]
    return (
        f'<Gather input="dtmf speech" numDigits="{digits}" timeout="7" speechTimeout="auto" '
        f'language={quoteattr(locale)} action={quoteattr(action)} method="POST">{say(prompt, lang)}</Gather>'
    )


def response(*verbs: str) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?><Response>' + "".join(verbs) + "</Response>"
