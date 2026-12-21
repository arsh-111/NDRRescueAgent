"""THE ONLY MODULE THAT KNOWS THE TMS WIRE FORMAT.

Status 2026-12-21: the sandbox host is NXDOMAIN, so nothing here was probed. Every item is tagged:
  UNVERIFIED (call)  = stated in the kick-off call / pack README, exact spelling unknown
  UNVERIFIED (guess) = our invention to make the client work; expect to change
When the sandbox is back: probe, fix this file, update docs/tms-api.md. app/tms/fake.py takes its paths and
headers from here but holds its own copy of the body shapes, so fix those in the same change.
"""

from typing import Any

from app.tms.models import Action, Address, NdrEvent, Reattempt, ShipmentState

# --- auth / headers -----------------------------------------------------------------------------
AUTH_HEADER = "X-API-Key"  # UNVERIFIED (guess): could be "Authorization: Bearer <key>"
IDEMPOTENCY_HEADER = "Idempotency-Key"  # UNVERIFIED (call): Karan named it; scope/replay semantics unknown
RETRY_AFTER_HEADER = "Retry-After"  # UNVERIFIED (guess): standard header; seconds assumed


def auth_headers(api_key: str) -> dict[str, str]:
    return {AUTH_HEADER: api_key}


# --- sandbox tenant -----------------------------------------------------------------------------
CREATE_TENANT_PATH = "/v1/sandbox/tenants"  # UNVERIFIED (call): path from README; body and response unknown
TENANT_KEY_FIELD = "api_key"  # UNVERIFIED (guess)

# --- NDR feed + pagination ----------------------------------------------------------------------
NDR_EVENTS_PATH = "/v1/ndr-events"  # UNVERIFIED (guess): the call only says "an NDR feed"
PAGE_SIZE = 50  # UNVERIFIED (call): "paginated, fifty per page"


def page_params(page: int) -> dict[str, Any]:
    return {"page": page, "page_size": PAGE_SIZE}  # UNVERIFIED (guess): page-number style vs cursor


def ndr_lookup_params(awb: str) -> dict[str, Any]:
    return {"awb": awb, "page": 1, "page_size": PAGE_SIZE}  # UNVERIFIED (guess): feed filter by AWB


def page_items(body: dict[str, Any]) -> list[dict[str, Any]]:
    return body["data"]  # UNVERIFIED (guess): list envelope key


def next_page(body: dict[str, Any], page: int) -> int | None:
    return page + 1 if body.get("has_more") else None  # UNVERIFIED (guess): end-of-feed signal


def parse_ndr_event(raw: dict[str, Any]) -> NdrEvent:
    # Field names match data/ndr_events.jsonl ("as the TMS sandbox seeds them"): MOST LIKELY correct.
    return NdrEvent.model_validate(raw)


# --- shipment read (read-before-write / verify-after-write) -----------------------------------
SHIPMENT_PATH = "/v1/shipments/{awb}"  # UNVERIFIED (guess)


def parse_shipment(raw: dict[str, Any]) -> ShipmentState:
    # UNVERIFIED (guess): every field name and value below.
    r = raw.get("reattempt")
    a = raw.get("address")
    return ShipmentState(
        awb=raw["awb"],
        reattempt=Reattempt(date=r["date"], slot=r["slot"]) if r else None,
        address=Address(**a) if a else None,
        payment_mode=raw.get("payment_mode", "COD"),
        rto=raw.get("status") == "RTO_INITIATED",
        opted_out=bool(raw.get("opted_out")),
    )


# --- writes -------------------------------------------------------------------------------------
WRITE_PATHS: dict[Action, str] = {
    Action.RESCHEDULE: "/v1/shipments/{awb}/reattempt",  # UNVERIFIED (guess)
    Action.ADDRESS_UPDATE: "/v1/shipments/{awb}/address",  # UNVERIFIED (guess)
    Action.RTO: "/v1/shipments/{awb}/rto",  # UNVERIFIED (guess)
    Action.PREPAID_SWITCH: "/v1/shipments/{awb}/prepaid-switch",  # UNVERIFIED (call: exists; path guessed)
    Action.OPT_OUT: "/v1/shipments/{awb}/opt-out",  # UNVERIFIED (call: exists; path + scope guessed)
}
WRITE_METHOD = "POST"  # UNVERIFIED (guess)


def write_body(action: Action, payload: dict[str, Any]) -> dict[str, Any]:
    # UNVERIFIED (guess): body field names. Payload is our outbox payload (see writeback/outbox.py).
    if action is Action.RESCHEDULE:
        return {"date": payload["date"], "slot": payload["slot"]}
    if action is Action.ADDRESS_UPDATE:
        return {"line1": payload["line1"], "landmark": payload["landmark"], "pincode": payload["pincode"]}
    return {}


# --- pincode serviceability ---------------------------------------------------------------------
PINCODE_PATH = "/v1/pincodes/{pincode}"  # UNVERIFIED (call: "there's a pincode endpoint"; path guessed)


def parse_pincode(raw: dict[str, Any]) -> bool:
    return bool(raw["serviceable"])  # UNVERIFIED (guess)


# --- errors ---------------------------------------------------------------------------------------
def error_code(raw: Any) -> str | None:
    # UNVERIFIED (guess): {"error": {"code": "...", "message": "..."}}
    if isinstance(raw, dict) and isinstance(raw.get("error"), dict):
        return raw["error"].get("code")
    return None
