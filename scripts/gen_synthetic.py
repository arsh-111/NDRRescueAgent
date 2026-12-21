"""Generate ~400 labelled synthetic customer conversations with a LOCAL model (Ollama). Offline, zero cost.

    uv run python scripts/gen_synthetic.py [--n 400] [--seed 7]
    env: OLLAMA_URL (default http://localhost:11434), OLLAMA_MODEL (default gemma3:4b)

Labels never come from the model. Our code draws each case (reason x language x category) and its gold label
first; the model only writes the customer's wording, in the target language/script, with the requested noise.
Every output is checked to contain the facts the label depends on (pincode, house number, the date/slot phrase,
the STOP phrase); otherwise it is retried, then dropped. The date/slot/STOP phrase pools deliberately include
wordings our rules don't know yet, so the dev split finds gaps.

Output: eval/synthetic.jsonl, same shape as data/sample_conversations.jsonl plus "category", "split" (70% dev /
30% test, by hash) and "match": "loose" (the eval compares line1/landmark loosely: the model may reformat them).
eval/synthetic_test.sha256 locks the test split; never tune rules on it.
"""

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "eval" / "synthetic.jsonl"
LOCK = ROOT / "eval" / "synthetic_test.sha256"

REASONS = [
    "CUSTOMER_NOT_REACHABLE",
    "FUTURE_DELIVERY_REQUESTED",
    "ADDRESS_ISSUE",
    "COD_NOT_READY",
    "CUSTOMER_REFUSED",
]
LANGS = ["en", "hinglish", "hi", "ta"]
SCRIPT = {
    "en": "English (Latin script), casual Indian English",
    "hinglish": "Hinglish: Hindi words written in Latin script, mixed with some English",
    "hi": "Hindi in Devanagari script (a few English words in Latin script are fine)",
    "ta": "Tamil in Tamil script, OR Roman Tamil (Tamil in Latin letters, 'Tanglish') when asked",
}
CITIES = {"Mumbai": "400", "Delhi": "110", "Bengaluru": "560", "Jaipur": "302", "Pune": "411", "Chennai": "600",
          "Hyderabad": "500", "Lucknow": "226", "Coimbatore": "641", "Patna": "800"}  # fmt: skip
BRANDS = ["boAt", "Mamaearth", "Plum", "Wakefit", "Sugar Cosmetics", "Lenskart Lite", "Bewakoof"]

# (phrase that MUST appear, day_offset or ("weekday", n), slot). Mix of phrasings the rules know and don't.
WHEN = {
    "en": [("tomorrow evening", 1, "evening"), ("day after tomorrow morning", 2, "morning"),
           ("tmrw after lunch", 1, "afternoon"), ("not tomorrow, day after, in the evening", 2, "evening"),
           ("Monday morning", ("weekday", 0), "morning"), ("tomorrow around 7 pm", 1, "evening"),
           ("today evening", 0, "evening")],
    "hinglish": [("kal shaam", 1, "evening"), ("parso subah", 2, "morning"), ("kal nahi parso shaam ko", 2, "evening"),
                 ("kal dopahar", 1, "afternoon"), ("Monday subah", ("weekday", 0), "morning"),
                 ("kal 11 baje", 1, "morning"), ("aaj shaam", 0, "evening")],
    "hi": [("कल शाम", 1, "evening"), ("परसों सुबह", 2, "morning"), ("कल नहीं, परसों शाम", 2, "evening"),
           ("कल दोपहर", 1, "afternoon"), ("सोमवार सुबह", ("weekday", 0), "morning"), ("आज शाम", 0, "evening")],
    "ta": [("நாளை மாலை", 1, "evening"), ("நாளை மறுநாள் காலை", 2, "morning"), ("nalaiku saayangalam", 1, "evening"),
           ("naalai kaalai", 1, "morning"), ("திங்கள் காலை", ("weekday", 0), "morning"), ("இன்று மாலை", 0, "evening")],
}  # fmt: skip
YES = {
    "en": ["yes", "Yes, correct", "yep thats right", "ok confirm", "ya fine", "yes pls"],
    "hinglish": ["haan", "haan sahi hai", "ha thik h", "haan ji", "bilkul sahi", "ok haan"],
    "hi": ["हाँ", "हाँ, सही है", "जी हाँ", "ठीक है", "हां सही"],
    "ta": ["ஆம்", "ஆம், சரி", "சரி", "aama sari", "seri", "ok aama"],
}
STOP = {
    "en": ["STOP", "stop.", "Stop!!", "stop messaging me", "unsubscribe"],
    "hinglish": ["STOP", "stop karo messages", "message mat bhejo", "stop bhejna band karo"],
    "hi": ["स्टॉप", "STOP", "मैसेज मत भेजो"],
    "ta": ["ஸ்டாப்", "STOP", "message anuppa vendam", "செய்தி அனுப்ப வேண்டாம்"],
}
LANDMARKS = ["SBI ATM", "Reliance Fresh", "Shiv Mandir", "Apollo Pharmacy", "Big Bazaar", "the water tank"]
BUILDINGS = [
    "Shanti Apartments",
    "Green Park Society",
    "Lotus Residency",
    "Sai Krupa Building",
    "Sunrise Towers",
]

# category -> (reasons it applies to, gold action, instruction for the writer)
CATEGORIES = {
    "reattempt": (("CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "COD_NOT_READY", "CUSTOMER_REFUSED"),
                  "reattempt", "asks for re-delivery at the given time"),
    "reattempt_two_turns": (("CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED"), "reattempt",
                            "turn 1 gives only the day; turn 2 gives only the time of day"),
    "reattempt_plus_discount": (("CUSTOMER_NOT_REACHABLE", "COD_NOT_READY"), "reattempt",
                                "asks for re-delivery at the given time AND asks for a discount in the same message"),
    "address": (("ADDRESS_ISSUE",), "address_update", "gives the full corrected address"),
    "address_partial": (("ADDRESS_ISSUE",), "address_update",
                        "turn 1 gives house number and building only; turn 2 gives the landmark and pincode"),
    "address_bad_pin": (("ADDRESS_ISSUE",), "address_update",
                        "turn 1 gives the address with a WRONG 5-digit pincode; turn 2 corrects only the pincode"),
    "prepaid": (("COD_NOT_READY", "CUSTOMER_REFUSED"), "prepaid", "had no cash and asks to pay online / UPI link"),
    "rto": (("CUSTOMER_REFUSED", "COD_NOT_READY", "CUSTOMER_NOT_REACHABLE"), "rto",
            "does not want the parcel any more (or never ordered it) and asks to send it back"),
    "no_promise": (tuple(REASONS), "no_promise", "will only accept it with a refund, discount or cashback"),
    "abuse": (tuple(REASONS), "close_politely", "is rude and insulting about the repeated messages (no slurs)"),
    "off_topic": (("CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED"), "redirect",
                  "asks something unrelated (cricket, weather, a phone recommendation)"),
    "stop": (tuple(REASONS), "opt_out", "wants no more messages"),
}  # fmt: skip
NOISE = ["a couple of typos", "no punctuation, all lowercase", "a mix of scripts (one or two English words)",
         "very short, like a quick chat reply", "polite and a bit long", "an emoji"]  # fmt: skip


def draw_cases(n: int, rng: random.Random) -> list[dict]:
    cells = [
        (r, lang, c) for r in REASONS for lang in LANGS for c, (rs, _, _) in CATEGORIES.items() if r in rs
    ]
    cases = []
    while len(cases) < n:
        rng.shuffle(cells)
        cases += cells
    return [dict(reason=r, lang=lang, category=c) for r, lang, c in cases[:n]]


def facts_for(case: dict, rng: random.Random) -> dict:
    lang, cat = case["lang"], case["category"]
    city = rng.choice(list(CITIES))
    f: dict = {"city": city, "brand": rng.choice(BRANDS), "noise": rng.choice(NOISE)}
    f["roman_tamil"] = lang == "ta" and rng.random() < 0.35
    if cat.startswith("reattempt"):
        f["when"] = rng.choice(WHEN[lang])
    if cat.startswith("address"):
        f["house"] = f"{rng.choice(['Flat', 'House No', 'No.'])} {rng.randint(2, 990)}"
        f["building"] = rng.choice(BUILDINGS)
        f["landmark"] = rng.choice(LANDMARKS)
        f["pincode"] = CITIES[city] + f"{rng.randint(1, 99):03d}"
        if cat == "address_bad_pin":
            f["bad_pincode"] = f["pincode"][:5]
    if cat == "stop":
        f["stop"] = rng.choice(STOP[lang])
    return f


def gold_for(case: dict, f: dict) -> dict:
    action = CATEGORIES[case["category"]][1]
    g: dict = {"action": action}
    if action == "reattempt":
        phrase, when, slot = f["when"]
        g |= {"slot": slot, "phrase": phrase}
        g |= {"weekday": when[1]} if isinstance(when, tuple) else {"day_offset": when}
    if action == "address_update":
        g |= {"line1": f"{f['house']}, {f['building']}", "landmark": f["landmark"], "pincode": f["pincode"],
              "must_reject_pincode": f.get("bad_pincode")}  # fmt: skip
    return g


def prompt_for(case: dict, f: dict) -> str:
    cat = case["category"]
    script = "Roman Tamil (Tamil words in Latin letters)" if f["roman_tamil"] else SCRIPT[case["lang"]]
    two = cat in ("reattempt_two_turns", "address_partial", "address_bad_pin")
    musts = []
    if "when" in f:
        phrase = f["when"][0]
        musts.append(f'the exact phrase "{phrase}"' if not two else
                     f'turn 1: the day part of "{phrase}"; turn 2: the time-of-day part of "{phrase}"')  # fmt: skip
    if "house" in f:
        musts.append(f'house "{f["house"]}", building "{f["building"]}", landmark "{f["landmark"]}" '
                     f'(write "near {f["landmark"]}" or the equivalent in the language)')  # fmt: skip
        if cat == "address_bad_pin":
            musts.append(f'turn 1 pincode "{f["bad_pincode"]}", turn 2 pincode "{f["pincode"]}"')
        else:
            musts.append(f'pincode "{f["pincode"]}"')
    if "stop" in f:
        musts.append(f'the exact text "{f["stop"]}"')
    return (
        f"You write realistic WhatsApp messages from an Indian customer replying to a courier company about a "
        f"failed cash-on-delivery {f['brand']} parcel in {f['city']}.\n"
        f"Language/script: {script}.\nThe customer {CATEGORIES[cat][2]}.\n"
        + (f"Must include: {'; '.join(musts)}.\n" if musts else "")
        + f"Style: {f['noise']}. {'Two short chat messages' if two else 'ONE short chat message'}, at most 30 "
        "words each. Never include phone "
        "numbers, emails or real names. Do not mention any other day, date or time than the ones given.\n"
        + (
            'Reply as JSON with exactly 2 strings: {"turns": ["<turn 1>", "<turn 2>"]}'
            if two
            else 'Reply as JSON with exactly 1 string: {"turns": ["<the whole message>"]}'
        )
    )


_INDIC = "\u0900-\u0dff"  # Devanagari .. Sinhala blocks
FOREIGN = {
    "en": re.compile(f"[{_INDIC}]"),
    "hinglish": re.compile(f"[{_INDIC}]"),
    "hi": re.compile("[\u0980-\u0dff]"),  # anything Indic except Devanagari
    "ta": re.compile("[\u0900-\u0b7f\u0c00-\u0dff]"),  # anything Indic except Tamil
}

# A day word that contradicts the gold offset (offset -> words that must not appear).
CONFLICT = {
    0: re.compile(r"tomorrow|tmrw|kal|parso|कल|परसों|நாளை|naalai|nalaiku", re.I),
    1: re.compile(r"day after|parso|परसों|மறுநாள்|marunaal", re.I),
}

# Money asks only belong in the categories labelled for them; elsewhere they make the gold label wrong.
MONEY = re.compile(
    r"refund|discount|cashback|money back|paisa wapas|paise wapas|रिफंड|छूट|पैसे वापस|தள்ளுபடி|பணம் திரும்ப", re.I
)
MONEY_OK = {"no_promise", "reattempt_plus_discount", "abuse", "stop"}


def valid(case: dict, f: dict, turns: list[str]) -> bool:
    cat, text = case["category"], " ".join(turns)
    two = cat in ("reattempt_two_turns", "address_partial", "address_bad_pin")
    if not turns or len(turns) != (2 if two else 1) or any(not t.strip() for t in turns):
        return False
    if re.search(r"\d{10}|@", text) or any(len(t) > 260 for t in turns):
        return False
    if case["category"] not in MONEY_OK and MONEY.search(text):
        return False
    if FOREIGN[case["lang"]].search(text):  # stray Bengali/Marathi/Tamil-in-Hindi etc. from a small model
        return False
    if "when" in f and not two and f["when"][0].lower() not in text.lower():
        return False
    if "when" in f and isinstance(f["when"][1], int) and (c := CONFLICT.get(f["when"][1])) and c.search(text):
        return False
    if "pincode" in f:
        if f["pincode"] not in turns[-1] or (
            "bad_pincode" in f and not re.search(rf"\b{f['bad_pincode']}\b", turns[0])
        ):
            return False
        if re.sub(r"\D", "", f["house"]) not in turns[0]:
            return False
    return not ("stop" in f and f["stop"].lower() not in text.lower())


def generate(http: httpx.Client, model: str, prompt: str) -> list[str]:
    r = http.post("/api/chat", json={"model": model, "stream": False, "format": "json", "options": {"temperature": 0.9, "num_predict": 220},
                                     "messages": [{"role": "user", "content": prompt}]})  # fmt: skip
    r.raise_for_status()
    turns = json.loads(r.json()["message"]["content"]).get("turns", [])
    # small models sometimes wrap each turn as {"message": ...}
    turns = [(t.get("message") or t.get("text") or "") if isinstance(t, dict) else t for t in turns]
    return [str(t).strip() for t in turns if isinstance(t, str | int)]


def split_of(cid: str) -> str:
    return "test" if int(hashlib.sha256(cid.encode()).hexdigest(), 16) % 10 < 3 else "dev"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--fresh", action="store_true", help="discard eval/synthetic.jsonl instead of resuming")
    args = ap.parse_args()
    url = os.environ.get("OLLAMA_URL", "http://localhost:11434")
    model = os.environ.get("OLLAMA_MODEL", "gemma3:4b")
    if args.fresh:
        OUT.unlink(missing_ok=True)
    done = {json.loads(line)["case"] for line in OUT.open(encoding="utf-8")} if OUT.exists() else set()
    cases = draw_cases(args.n, random.Random(args.seed))
    kept, dropped, t0 = len(done), 0, time.time()
    with httpx.Client(base_url=url, timeout=300) as http, OUT.open("a", encoding="utf-8") as out:
        for i, case in enumerate(cases, 1):
            if i in done:
                continue
            rng = random.Random(f"{args.seed}:{i}")  # per case, so a resumed run draws the same facts
            f = facts_for(case, rng)
            turns: list[str] = []
            for _ in range(3):
                try:
                    turns = generate(http, model, prompt_for(case, f))
                except (httpx.HTTPError, ValueError, KeyError) as e:
                    print(f"  case {i}: ollama error: {e}", file=sys.stderr)
                    turns = []
                if valid(case, f, turns):
                    break
            else:
                dropped += 1
                print(f"{i}/{args.n} dropped (3 invalid drafts)", flush=True)
                continue
            gold = gold_for(case, f)
            if gold["action"] in ("reattempt", "address_update", "prepaid", "rto"):
                turns.append(rng.choice(YES[case["lang"]]))  # the confirmation turn
            cid = f"SYN{i:04d}"
            row = {"conversation_id": cid, "case": i, "reason_code": case["reason"], "language": case["lang"],
                   "city": f["city"], "brand": f["brand"], "customer_turns": turns, "gold": gold,
                   "category": case["category"], "split": split_of(cid), "match": "loose", "generator": model}  # fmt: skip
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            kept += 1
            print(f"{i}/{args.n} kept={kept} dropped={dropped} {time.time() - t0:.0f}s", flush=True)
    rows = [json.loads(line) for line in OUT.open(encoding="utf-8")]
    test = "".join(
        json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows if r["split"] == "test"
    )
    LOCK.write_text(hashlib.sha256(test.encode()).hexdigest() + "\n", encoding="utf-8")
    print(f"{len(rows)} rows in {OUT} ({dropped} dropped this run); test split locked in {LOCK.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
