"""Twilio webhooks for the outbound call. Each answer (speech or keypad) goes through the same orchestrator as
chat, so the read-back, the confirmation, the TMS write and the timeline are identical."""

import re
from urllib.parse import parse_qsl

from fastapi import APIRouter, HTTPException, Request, Response

from app.agent.orchestrator import get_orchestrator
from app.config import public_url
from app.db.models import Conversation
from app.db.session import SessionLocal
from app.timeline.service import append
from app.voice import twilio

router = APIRouter(prefix="/api/voice", include_in_schema=False)

T: dict[str, dict[str, str]] = {
    "intro": {
        "en": "Hello {name}, this is Dellivery calling about your {brand} order. Our courier could not deliver it.",
        "hinglish": "Namaste {name}, Dellivery se call kar rahe hain, aapke {brand} order ke baare mein. Courier delivery nahi kar paya.",
        "hi": "नमस्ते {name}, Dellivery से आपके {brand} ऑर्डर के बारे में कॉल कर रहे हैं। कूरियर डिलीवरी नहीं कर पाया।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் பற்றி Dellivery இலிருந்து அழைக்கிறோம். கூரியர் டெலிவரி செய்ய முடியவில்லை.",
    },
    "menu": {
        "en": "When should we deliver? Say a day and time, like tomorrow evening. Or press 1 for tomorrow morning, 2 for tomorrow evening, 3 for day after tomorrow morning, 4 for day after tomorrow evening, 9 if you don't want it, or 0 to speak to our team.",
        "hinglish": "Delivery kab karein? Din aur time boliye, jaise kal shaam. Ya kal subah ke liye 1 dabaiye, kal shaam ke liye 2, parso subah ke liye 3, parso shaam ke liye 4, order nahi chahiye toh 9, ya hamari team se baat ke liye 0.",
        "hi": "डिलीवरी कब करें? दिन और समय बोलिए, जैसे कल शाम। या कल सुबह के लिए 1 दबाइए, कल शाम के लिए 2, परसों सुबह के लिए 3, परसों शाम के लिए 4, ऑर्डर नहीं चाहिए तो 9, या हमारी टीम से बात के लिए 0।",
        "ta": "எப்போது டெலிவரி செய்யலாம்? நாள் மற்றும் நேரத்தைச் சொல்லுங்கள், உதாரணமாக நாளை மாலை. அல்லது நாளை காலைக்கு 1, நாளை மாலைக்கு 2, நாளை மறுநாள் காலைக்கு 3, நாளை மறுநாள் மாலைக்கு 4, வேண்டாம் என்றால் 9, எங்கள் குழுவிடம் பேச 0 அழுத்தவும்.",
    },
    "yes_no": {
        "en": "Press 1 for yes, or 2 for no.",
        "hinglish": "Haan ke liye 1, nahi ke liye 2 dabaiye.",
        "hi": "हाँ के लिए 1, नहीं के लिए 2 दबाइए।",
        "ta": "ஆம் என்றால் 1, இல்லை என்றால் 2 அழுத்தவும்.",
    },
    "no_input": {
        "en": "We didn't hear anything. We'll keep the chat open for you. Goodbye.",
        "hinglish": "Kuch sunai nahi diya. Chat par aapka intezaar rahega. Dhanyavaad.",
        "hi": "कुछ सुनाई नहीं दिया। चैट पर आपका इंतज़ार रहेगा। धन्यवाद।",
        "ta": "எதுவும் கேட்கவில்லை. சாட்டில் காத்திருக்கிறோம். நன்றி.",
    },
    "bye": {"en": "Thank you. Goodbye.", "hinglish": "Dhanyavaad.", "hi": "धन्यवाद।", "ta": "நன்றி."},
}

# Keypad answers become the words a customer would type, in their language, so the same NLU reads them
# (and the conversation's language doesn't flip to English on a key press).
KEYS: dict[str, dict[str, str]] = {
    "en": {"1": "tomorrow morning", "2": "tomorrow evening", "3": "day after tomorrow morning",
           "4": "day after tomorrow evening", "9": "I don't want it", "0": "I want to talk to a person"},
    "hinglish": {"1": "kal subah", "2": "kal shaam", "3": "parso subah", "4": "parso shaam",
                 "9": "nahi chahiye", "0": "kisi se baat karni hai"},
    "hi": {"1": "कल सुबह", "2": "कल शाम", "3": "परसों सुबह", "4": "परसों शाम", "9": "नहीं चाहिए",
           "0": "किसी से बात करनी है"},
    "ta": {"1": "நாளை காலை", "2": "நாளை மாலை", "3": "நாளை மறுநாள் காலை", "4": "நாளை மறுநாள் மாலை",
           "9": "வேண்டாம்", "0": "மனிதரிடம் பேச வேண்டும்"},
}  # fmt: skip
YES_NO = {
    "en": {"1": "yes", "2": "no"},
    "hinglish": {"1": "haan", "2": "nahi"},
    "hi": {"1": "हाँ", "2": "नहीं"},
    "ta": {"1": "ஆம்", "2": "இல்லை"},
}
MAX_TURNS = 6  # then hang up politely; the chat stays open


def spoken(replies: list[str]) -> str:
    """Chat text, made for the ear: no "(yes/no)" hint, no "Reply STOP" line (STOP is a chat keyword)."""
    out = []
    for r in replies:
        r = re.sub(r"\s*\([^()]*/[^()]*\)\s*$", "", r)
        r = re.sub(r"[^.!?।]*\bSTOP\b[^.!?।]*[.!?।]?", "", r)
        out.append(r.strip())
    return " ".join(x for x in out if x)


async def _verified_form(request: Request) -> dict[str, str]:
    form = dict(parse_qsl((await request.body()).decode(), keep_blank_values=True))  # Twilio: urlencoded
    # Twilio signs the public URL it called; behind Render's proxy request.url is the internal one.
    url = public_url() + request.url.path + (f"?{request.url.query}" if request.url.query else "")
    if not twilio.signature_ok(url, form, request.headers.get("X-Twilio-Signature", "")):
        raise HTTPException(403, "bad signature")
    return form


def _xml(body: str) -> Response:
    return Response(body, media_type="application/xml")


def _lang(conv: Conversation) -> str:
    return conv.language if conv.language in T["bye"] else "en"


@router.post("/{conversation_id}/start")
async def start(conversation_id: str, request: Request) -> Response:
    await _verified_form(request)
    async with SessionLocal() as s:
        conv = await s.get(Conversation, conversation_id)
        if conv is None or conv.status != "open" or conv.taken_over:
            return _xml(twilio.response("<Hangup/>"))
        L, st = _lang(conv), conv.state or {}
        append(s, type="voice_call_answered", tenant_fp=conv.tenant_fp, awb=conv.awb, conversation_id=conv.id)
        await s.commit()
    action = f"{public_url()}/api/voice/{conversation_id}/answer?turn=1"
    return _xml(
        twilio.response(
            twilio.say(T["intro"][L].format(name=st.get("name", ""), brand=st.get("brand", "")), L),
            twilio.gather(T["menu"][L], L, action),
            twilio.say(T["no_input"][L], L),
            "<Hangup/>",
        )
    )


@router.post("/{conversation_id}/answer")
async def answer(conversation_id: str, request: Request, turn: int = 1) -> Response:
    form = await _verified_form(request)
    async with SessionLocal() as s:
        conv = await s.get(Conversation, conversation_id)
        if conv is None:
            return _xml(twilio.response("<Hangup/>"))
        L, stage = _lang(conv), (conv.state or {}).get("stage")
    digits, speech = form.get("Digits", ""), form.get("SpeechResult", "").strip()
    if stage == "confirm" and digits in YES_NO[L]:
        text = YES_NO[L][digits]
    else:
        text = KEYS[L].get(digits, "") or speech
    if not text:
        return _xml(twilio.response(twilio.say(T["no_input"][L], L), "<Hangup/>"))

    replies = await get_orchestrator().handle(conversation_id, text)

    async with SessionLocal() as s:
        conv = await s.get(Conversation, conversation_id)
        assert conv is not None
        L, stage = _lang(conv), (conv.state or {}).get("stage")
        finished = conv.status != "open" or conv.taken_over or stage == "done" or not replies
    said = spoken(replies)
    if finished or turn >= MAX_TURNS:
        return _xml(twilio.response(twilio.say(f"{said} {T['bye'][L]}".strip(), L), "<Hangup/>"))
    action = f"{public_url()}/api/voice/{conversation_id}/answer?turn={turn + 1}"
    if stage == "confirm":  # read the outcome back, then 1 = yes, 2 = no
        ask = twilio.gather(f"{said} {T['yes_no'][L]}", L, action)
    else:  # still missing something: say what the agent said, then offer the menu again
        ask = twilio.say(said, L) + twilio.gather(T["menu"][L], L, action)
    return _xml(twilio.response(ask, twilio.say(T["no_input"][L], L), "<Hangup/>"))


@router.post("/{conversation_id}/status", status_code=204)
async def status(conversation_id: str, request: Request) -> Response:
    form = await _verified_form(request)
    async with SessionLocal() as s:
        conv = await s.get(Conversation, conversation_id)
        if conv is not None:
            append(
                s,
                type="voice_call_ended",
                tenant_fp=conv.tenant_fp,
                awb=conv.awb,
                conversation_id=conv.id,
                call_status=form.get("CallStatus", ""),
                duration_s=form.get("CallDuration", ""),
            )
            await s.commit()
    return Response(status_code=204)
