"""Deterministic checks: pincode format/city, re-attempt date + slot (brief: today..+3 days, no Sundays)."""

import re
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))  # India has no DST, so a fixed offset is exact
MAX_DAYS_AHEAD = 3
SLOTS = {"morning": (9, 12), "afternoon": (12, 16), "evening": (16, 20)}  # local hours [start, end)
MIN_LEAD_HOURS = 2  # same-day slot must start at least this far ahead (courier cut-off unknown: Q3)

# From the seed data (docs/data-notes.md): every pincode's 3-digit prefix matched its city.
CITY_PIN_PREFIX = {
    "mumbai": "400",
    "delhi": "110",
    "bengaluru": "560",
    "bangalore": "560",
    "jaipur": "302",
    "pune": "411",
    "coimbatore": "641",
    "lucknow": "226",
    "hyderabad": "500",
    "chennai": "600",
    "patna": "800",
}


def now_ist() -> datetime:
    return datetime.now(IST)


def is_valid_pincode(pin: str | None) -> bool:
    return bool(pin and re.fullmatch(r"[1-9]\d{5}", pin))


def pincode_matches_city(pin: str, city: str | None) -> bool | None:
    """None when we don't know the city's prefix."""
    prefix = CITY_PIN_PREFIX.get((city or "").strip().lower())
    return None if prefix is None else pin.startswith(prefix)


def city_for_pincode(pin: str) -> str | None:
    """Our city name for a pincode prefix we know (title case), else None."""
    names = {"bangalore": "Bengaluru"}
    for city, prefix in CITY_PIN_PREFIX.items():
        if pin.startswith(prefix):
            return names.get(city, city.title())
    return None


def check_reattempt(d: date, slot: str, now: datetime | None = None) -> tuple[str | None, date | None]:
    """Returns (problem, suggested_date). problem is None when the date+slot is bookable."""
    now = now or now_ist()
    today = now.date()
    if d < today:
        return "past", next_working_day(today, now, slot)
    if (d - today).days > MAX_DAYS_AHEAD:
        return "too_far", None
    if d.weekday() == 6:
        nxt = d + timedelta(days=1)
        return "sunday", nxt if (nxt - today).days <= MAX_DAYS_AHEAD else d - timedelta(days=1)
    if d == today and SLOTS[slot][0] - (now.hour + now.minute / 60) < MIN_LEAD_HOURS:
        return "slot_passed", next_working_day(today + timedelta(days=1), now, slot)
    return None, None


def next_working_day(start: date, now: datetime, slot: str) -> date:
    d = start
    while d.weekday() == 6 or (d == now.date() and SLOTS[slot][0] - now.hour < MIN_LEAD_HOURS):
        d += timedelta(days=1)
    return d
