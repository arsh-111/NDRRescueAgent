"""Language + script detection: en | hinglish (Roman Hindi) | hi (Devanagari) | ta (Tamil incl. Tanglish).

Re-run every turn. Short, signal-free replies ("ok", "STOP", "411021") keep the previous language.
"""

import re

LANGS = ("en", "hinglish", "hi", "ta")

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
TAMIL = re.compile(r"[\u0B80-\u0BFF]")
LATIN_WORD = re.compile(r"[a-z]+")

# Unambiguous Roman-Hindi words (no English homographs like "do", "main", "par", "to").
HINGLISH = set(
    """hai hain haan han haa hanji nahi nahin nai kal parso parson parsoon subah subha shaam sham dopahar
    theek thik sahi chahiye karo karna mera meri mere mujhe kya kyun kyu ghar toh bhej bhejo lunga lungi
    wala wali paas galat aaj bhai accha acha hoon tha thi bhi abhi wapas kab matlab baje ke ki ko raat
    aap aapka hum humko kaise kahan yahan wahan pagal bakwas bilkul jaldi baad pehle mat""".split()  # noqa: SIM905
)
# Roman Tamil.
TANGLISH = set(
    """naalai nalaiku nalai vendam venum veanum illa illai seri sari romba enna eppo vanga konjam nandri
    paravala sollunga kudunga maalai kaalai madhiyam mathiyam inniki indru naalaiku naalaikku nalaikku
    saayankaalam sayankalam saayangaalam sayangalam kaalaila kalaila anupunga anuppunga vaanga varunga
    pannunga pannala aama""".split()  # noqa: SIM905
)


def detect(text: str, previous: str | None = None) -> str:
    tamil = len(TAMIL.findall(text))
    deva = len(DEVANAGARI.findall(text))
    if tamil and tamil >= deva:
        return "ta"
    if deva:
        return "hi"
    words = LATIN_WORD.findall(text.lower())
    if not words:
        return previous or "en"
    ws = set(words)
    if ws & TANGLISH and len(ws & TANGLISH) >= len(ws & HINGLISH):
        return "ta"
    if ws & HINGLISH:
        return "hinglish"
    if previous and previous != "en" and len(words) <= 2:
        return previous  # "ok", "yes", "STOP": not enough signal to switch
    return "en"
