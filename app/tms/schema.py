"""THE ONLY MODULE THAT KNOWS THE TMS WIRE FORMAT.

VERIFIED against the sandbox (https://d2fx6o52qv8n2b.cloudfront.net) on 2026-12-21; request/response examples
are in docs/tms-api.md. app/tms/fake.py takes paths and headers from here and mirrors the body shapes.
"""

from typing import Any

from app.tms.models import Action, Address, NdrEvent, Reattempt, ShipmentState, TimelineEntry

# --- auth / headers -----------------------------------------------------------------------------
AUTH_HEADER = "Authorization"  # "Bearer <key>"
IDEMPOTENCY_HEADER = "Idempotency-Key"  # same key again -> original response replayed, no new change
RETRY_AFTER_HEADER = "Retry-After"  # integer seconds on 429


def auth_headers(api_key: str) -> dict[str, str]:
    return {AUTH_HEADER: f"Bearer {api_key}"}


def api_key_from(headers: Any) -> str:
    value = headers.get(AUTH_HEADER, "")
    return value[7:] if value.startswith("Bearer ") else ""


# --- sandbox --------------------------------------------------------------------------------------
CREATE_TENANT_PATH = "/v1/sandbox/tenants"  # body {"name"} -> 201 {"tenant_id","api_key","ndr_events"}
TENANT_KEY_FIELD = "api_key"
SANDBOX_NDR_PATH = "/v1/sandbox/ndr"  # {"reason_code","language","customer_name"} -> 201 NDR event
WEBHOOKS_PATH = "/v1/webhooks"  # {"url"} -> 200 {"url"}; event "ndr.created" (payload shape not observed)

# --- NDR feed + pagination ----------------------------------------------------------------------
NDR_PATH = "/v1/ndr"  # default (no status) lists OPEN NDRs only; closed ones drop out and pages shift
PAGE_SIZE = 50  # per_page is capped at 50 server-side


def page_params(page: int) -> dict[str, Any]:
    return {"page": page, "per_page": PAGE_SIZE}


def ndr_lookup_params(awb: str) -> dict[str, Any]:
    return {"awb": awb}  # returns open AND closed NDRs for the AWB, each with a "status" field


def page_items(body: dict[str, Any]) -> list[dict[str, Any]]:
    return body["data"]


def next_page(body: dict[str, Any], page: int) -> int | None:
    return body.get("next_page")


def last_page(body: dict[str, Any]) -> int:
    return max(1, -(-int(body.get("total", 0)) // PAGE_SIZE))


def parse_ndr_event(raw: dict[str, Any]) -> NdrEvent:
    return NdrEvent.model_validate(raw)


# --- shipment read (read-before-write / verify-after-write) -----------------------------------
SHIPMENT_PATH = "/v1/shipments/{awb}"
STATUS_REATTEMPT = "REATTEMPT_SCHEDULED"
STATUS_RTO = "RTO_CONFIRMED"
PREPAID_MODES = ("PREPAID", "PREPAID_PENDING")  # payment-mode write sets PREPAID_PENDING + payment_link

# timeline "event" written by each action; "detail" carries our note/reason tag where the API has one
TIMELINE_EVENT = {
    Action.RESCHEDULE: "REATTEMPT_SCHEDULED",  # detail "YYYY-MM-DD slot: <note>"
    Action.ADDRESS_UPDATE: "ADDRESS_UPDATED",  # detail "<line1>, <pincode>"
    Action.RTO: "RTO_CONFIRMED",  # detail "<reason>"
    Action.PREPAID_SWITCH: "PAYMENT_LINK_SENT",  # detail "<payment link>"
    Action.OPT_OUT: "CUSTOMER_OPTED_OUT",  # detail ""
}


def parse_shipment(raw: dict[str, Any]) -> ShipmentState:
    r = raw.get("next_attempt")
    a = raw.get("address")
    return ShipmentState(
        awb=raw["awb"],
        status=raw.get("status", ""),
        reattempt=Reattempt(date=r["date"], slot=r["slot"]) if r else None,
        address=Address(**a) if a else None,
        payment_mode=raw.get("payment_mode", "COD"),
        opted_out=bool(raw.get("opted_out")),
        timeline=[TimelineEntry(**t) for t in raw.get("timeline", [])],
    )


# --- writes -------------------------------------------------------------------------------------
WRITE_PATHS: dict[Action, str] = {
    Action.RESCHEDULE: "/v1/shipments/{awb}/reattempt",
    Action.ADDRESS_UPDATE: "/v1/shipments/{awb}/address",
    Action.RTO: "/v1/shipments/{awb}/rto",
    Action.PREPAID_SWITCH: "/v1/shipments/{awb}/payment-mode",
    Action.OPT_OUT: "/v1/shipments/{awb}/opt-out",
}
WRITE_METHOD = "POST"


def write_body(action: Action, payload: dict[str, Any], tag: str) -> dict[str, Any]:
    """tag goes into the note/reason so verify-after-write can find OUR write in the shipment timeline."""
    if action is Action.RESCHEDULE:
        return {"date": payload["date"], "slot": payload["slot"], "note": tag}
    if action is Action.ADDRESS_UPDATE:  # city must be sent: omitted, the TMS keeps the OLD city
        return {k: payload[k] for k in ("line1", "landmark", "city", "pincode")}
    if action is Action.RTO:
        return {"reason": f"{payload.get('reason', 'customer_confirmed')} {tag}"}
    if action is Action.PREPAID_SWITCH:
        return {"mode": "prepaid"}
    return {}


# --- pincode serviceability ---------------------------------------------------------------------
PINCODE_PATH = "/v1/pincodes/{pincode}"  # {"pincode","valid","serviceable"}; non-digits -> 404


def parse_pincode(raw: dict[str, Any]) -> bool:
    return bool(raw.get("valid")) and bool(raw["serviceable"])


# --- errors ---------------------------------------------------------------------------------------
# {"error": {"code", "message"}}. Codes seen: UNAUTHORIZED 401, NOT_FOUND 404, BAD_JSON 400, BAD_DATE 422,
# BAD_SLOT 422, BAD_PINCODE 422, NOT_SERVICEABLE 422, BAD_MODE 422, OPTED_OUT 409, RATE_LIMITED 429,
# INTERNAL 500 ("Upstream timeout", random ~1 in 15 calls).
def error_code(raw: Any) -> str | None:
    if isinstance(raw, dict) and isinstance(raw.get("error"), dict):
        return raw["error"].get("code")
    return None
