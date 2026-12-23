"""In-process fake of the Dellivery TMS sandbox API, as an httpx transport.

Paths and headers come from app/tms/schema.py; body shapes and behaviour mirror what we probed on the real
sandbox on 2026-12-21 (docs/tms-api.md). Not mirrored: random 5xx (use inject()/chaos) and the reattempt
date window (shortcut: our app enforces it before writing; add it here if a test needs the 422).

Every applied change is appended to `self.writes`, so tests can assert "exactly one change".
"""

import json
import random
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from app.tms import schema
from app.tms.models import Action


class SimulatedCrash(Exception):
    """Raised after a write is applied, to simulate the process dying before it records the result."""


FAULTS = {"500", "429", "connect_error", "lost_timeout", "lost_500", "crash"}
PRE_APPLY = {"500", "429", "connect_error"}


@dataclass
class Fault:
    kind: str
    on: str = "any"  # any | read | write
    retry_after: float | None = None


@dataclass
class Tenant:
    events: list[dict[str, Any]]
    shipments: dict[str, dict[str, Any]] = field(default_factory=dict)


FAKE_KEY_PREFIX = "sk_fake_"

REMARKS = {
    "CUSTOMER_NOT_REACHABLE": "Phone switched off, no answer at door",
    "FUTURE_DELIVERY_REQUESTED": "Customer asked to come later",
    "ADDRESS_ISSUE": "Address incomplete, house number missing",
    "CUSTOMER_REFUSED": "Refused at door",
    "COD_NOT_READY": "Customer did not have cash",
}


def make_event(
    awb: str,
    reason: str = "CUSTOMER_NOT_REACHABLE",
    *,
    lang: str | None = None,
    city: str = "Mumbai",
    pincode: str = "400013",
    phone: str = "9000000000",
    brand: str = "boAt",
    remark: str | None = None,
) -> dict[str, Any]:
    """One dataset-shaped NDR event (see docs/data-notes.md)."""
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": brand,
        "reason_code": reason,
        "courier_remark": remark if remark is not None else REMARKS.get(reason, ""),
        "attempt_no": 1,
        "attempted_at": "2026-12-13T10:57:03.180Z",
        "payment_mode": "COD",
        "cod_amount": 399,
        "customer": {"name": "Kavya Sharma", "phone": phone, "preferred_language": lang},
        "address": {"line1": "108, Civil Lines", "city": city, "pincode": pincode},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


def make_events(n: int, prefix: str = "AWB", mixed: bool = False) -> list[dict[str, Any]]:
    """n events; mixed=True cycles through all reason codes, else all CUSTOMER_NOT_REACHABLE."""
    reasons = list(REMARKS) if mixed else ["CUSTOMER_NOT_REACHABLE"]
    return [make_event(f"{prefix}{i:06d}", reasons[i % len(reasons)], phone=f"9{i:09d}") for i in range(n)]


def _route(template: str) -> re.Pattern[str]:
    p = re.escape(template)
    for name in ("awb", "pincode"):
        p = p.replace(re.escape("{" + name + "}"), f"(?P<{name}>[^/]+)")
    return re.compile(f"^{p}$")


SHIPMENT_RE = _route(schema.SHIPMENT_PATH)
PINCODE_RE = _route(schema.PINCODE_PATH)
WRITE_RES = {action: _route(path) for action, path in schema.WRITE_PATHS.items()}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _err(status: int, code: str, message: str = "") -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message or code}})


class FakeTMS:
    def __init__(self, honour_idempotency: bool = True, serviceable: Callable[[str], bool] | None = None):
        self.honour_idempotency = honour_idempotency
        # Like the sandbox: 999999 is a valid pincode we don't deliver to (docs/tms-api.md).
        self.serviceable = serviceable or (
            lambda p: len(p) == 6 and p.isdigit() and p[0] != "0" and p != "999999"
        )
        self.tenants: dict[str, Tenant] = {}
        self.writes: list[tuple[str, str, Action, dict[str, Any]]] = []  # (api_key, awb, action, body)
        self.requests: list[httpx.Request] = []
        self.faults: list[Fault] = []
        self.idem: dict[tuple[str, str], httpx.Response] = {}
        self.chaos: tuple[random.Random, float] | None = None  # (rng, probability of a random fault)
        self.webhooks: list[str] = []

    # --- setup ---
    def add_tenant(self, api_key: str, events: list[dict[str, Any]]) -> None:
        t = Tenant(events=events)
        for e in events:
            self._add_shipment(t, e)
        self.tenants[api_key] = t

    @staticmethod
    def _add_shipment(t: Tenant, e: dict[str, Any]) -> None:
        t.shipments[e["awb"]] = {
            "awb": e["awb"],
            "brand": e["brand"],
            "status": "NDR",
            "payment_mode": e["payment_mode"],
            "cod_amount": e.get("cod_amount"),
            "address": dict(e["address"]),
            "next_attempt": None,
            "opted_out": False,
            "timeline": [{"at": e["attempted_at"], "event": "DELIVERY_FAILED", "detail": e["reason_code"]}],
        }

    def create_tenant(self, events: list[dict[str, Any]]) -> str:
        key = f"{FAKE_KEY_PREFIX}{secrets.token_hex(8)}"
        self.add_tenant(key, events)
        return key

    def inject(self, kind: str, times: int = 1, on: str = "any", retry_after: float | None = None) -> None:
        assert kind in FAULTS
        self.faults.extend(Fault(kind, on, retry_after) for _ in range(times))

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def changes(self, awb: str | None = None, action: Action | None = None) -> list:
        return [w for w in self.writes if (awb is None or w[1] == awb) and (action is None or w[2] == action)]

    # --- request handling ---
    def _take_fault(self, is_write: bool) -> Fault | None:
        for i, f in enumerate(self.faults):
            if f.on == "any" or (f.on == "write") == is_write:
                return self.faults.pop(i)
        if self.chaos:
            rng, p = self.chaos
            if rng.random() < p:
                kinds = ["500", "429", "connect_error"] + (["lost_timeout", "lost_500"] if is_write else [])
                return Fault(rng.choice(kinds), retry_after=0.01)
        return None

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.method == "POST" and path == schema.CREATE_TENANT_PATH:
            key = self.create_tenant(make_events(120, prefix=f"T{len(self.tenants)}", mixed=True))
            return httpx.Response(
                201, json={"tenant_id": key[-8:], schema.TENANT_KEY_FIELD: key, "ndr_events": 120}
            )

        api_key = schema.api_key_from(request.headers)
        tenant = self.tenants.get(api_key)
        if tenant is None:
            return _err(401, "UNAUTHORIZED", "Missing or invalid API key")

        if request.method == "POST" and path in (schema.SANDBOX_NDR_PATH, schema.WEBHOOKS_PATH):
            return self._sandbox(tenant, request)
        write = next(((a, m) for a, r in WRITE_RES.items() if (m := r.match(path))), None)
        is_write = request.method == schema.WRITE_METHOD and write is not None
        fault = self._take_fault(is_write)
        if fault and fault.kind in PRE_APPLY:
            if fault.kind == "connect_error":
                raise httpx.ConnectError("simulated connect error", request=request)
            headers = (
                {schema.RETRY_AFTER_HEADER: str(fault.retry_after)} if fault.retry_after is not None else {}
            )
            code = "RATE_LIMITED" if fault.kind == "429" else "INTERNAL"
            return httpx.Response(int(fault.kind), headers=headers, json={"error": {"code": code}})

        if is_write:
            assert write is not None
            resp = self._write(api_key, tenant, write[0], write[1]["awb"], request)
        else:
            resp = self._read(tenant, request)

        if fault and fault.kind == "lost_timeout":
            raise httpx.ReadTimeout("simulated lost response", request=request)
        if fault and fault.kind == "lost_500":
            return _err(500, "INTERNAL", "Upstream timeout")
        if fault and fault.kind == "crash":
            raise SimulatedCrash()
        return resp

    def _read(self, tenant: Tenant, request: httpx.Request) -> httpx.Response:
        path, q = request.url.path, request.url.params
        if path == schema.NDR_PATH:
            if awb := q.get("awb"):
                hits = [
                    {**e, "status": self._ndr_status(tenant, e)} for e in tenant.events if e["awb"] == awb
                ]
                return httpx.Response(
                    200, json={"data": hits, "page": 1, "per_page": 1, "total": len(hits), "next_page": None}
                )
            status = q.get("status", "open")
            events = [e for e in tenant.events if self._ndr_status(tenant, e) == status]
            page, size = int(q.get("page", 1)), min(int(q.get("per_page", schema.PAGE_SIZE)), 50)
            chunk = events[(page - 1) * size : page * size]
            more = page * size < len(events)
            return httpx.Response(
                200,
                json={
                    "data": chunk,
                    "page": page,
                    "per_page": size,
                    "total": len(events),
                    "next_page": page + 1 if more else None,
                },
            )
        if m := SHIPMENT_RE.match(path):
            shp = tenant.shipments.get(m["awb"])
            return httpx.Response(200, json=shp) if shp else _err(404, "NOT_FOUND", "No such shipment")
        if m := PINCODE_RE.match(path):
            pin = m["pincode"]
            if not pin.isdigit():
                return _err(404, "NOT_FOUND", "No such route")
            valid = len(pin) == 6 and pin[0] != "0"
            return httpx.Response(
                200, json={"pincode": pin, "valid": valid, "serviceable": valid and self.serviceable(pin)}
            )
        return _err(404, "NOT_FOUND", "No such route")

    @staticmethod
    def _ndr_status(tenant: Tenant, e: dict[str, Any]) -> str:
        shp = tenant.shipments[e["awb"]]
        return "closed" if shp["status"] in (schema.STATUS_REATTEMPT, schema.STATUS_RTO) else "open"

    def _sandbox(self, tenant: Tenant, request: httpx.Request) -> httpx.Response:
        if request.url.path == schema.WEBHOOKS_PATH:
            body = _json(request)
            self.webhooks.append(body.get("url", ""))
            return httpx.Response(200, json={"url": body.get("url")})
        body = _json(request)
        awb = f"DLVS{secrets.token_hex(4).upper()}"
        e = make_event(awb, body.get("reason_code", "CUSTOMER_NOT_REACHABLE"), lang=body.get("language"))
        e["ndr_id"], e["attempt_no"], e["attempted_at"] = f"NDRS{secrets.token_hex(4).upper()}", 2, _now()
        e["courier_remark"] = REMARKS["CUSTOMER_NOT_REACHABLE"]  # the real sandbox does this for every reason
        if body.get("customer_name"):
            e["customer"]["name"] = body["customer_name"]
        tenant.events.append(e)
        self._add_shipment(tenant, e)
        return httpx.Response(201, json=e)

    def _write(
        self, api_key: str, tenant: Tenant, action: Action, awb: str, req: httpx.Request
    ) -> httpx.Response:
        idem_key = req.headers.get(schema.IDEMPOTENCY_HEADER)
        if self.honour_idempotency and idem_key and (api_key, idem_key) in self.idem:
            return self.idem[(api_key, idem_key)]  # replay: same response, even if the body differs
        shp = tenant.shipments.get(awb)
        if shp is None:
            return _err(404, "NOT_FOUND", "No such shipment")
        try:
            body = _json(req)
        except ValueError:
            return _err(400, "BAD_JSON", "Body is not JSON")
        if shp["opted_out"] and action is not Action.OPT_OUT:
            return _err(409, "OPTED_OUT", "Customer opted out of messages")

        if action is Action.RESCHEDULE:
            if body.get("slot") not in ("morning", "afternoon", "evening"):
                return _err(422, "BAD_SLOT", "slot must be morning, afternoon or evening")
            shp["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            shp["status"] = schema.STATUS_REATTEMPT
            note = f": {body['note']}" if body.get("note") else ""
            detail = f"{body['date']} {body['slot']}{note}"
        elif action is Action.ADDRESS_UPDATE:
            pin = str(body.get("pincode", ""))
            if not (len(pin) == 6 and pin.isdigit()):
                return _err(422, "BAD_PINCODE", "pincode must be 6 digits")
            if not self.serviceable(pin):
                return _err(422, "NOT_SERVICEABLE", "We do not deliver to this pincode")
            shp["address"].update({k: body[k] for k in ("line1", "landmark", "city", "pincode") if k in body})
            detail = f"{body.get('line1')}, {pin}"
        elif action is Action.RTO:
            shp["status"] = schema.STATUS_RTO
            detail = body.get("reason", "")
        elif action is Action.PREPAID_SWITCH:
            if body.get("mode") != "prepaid":
                return _err(422, "BAD_MODE", "Only prepaid is supported")
            shp["payment_mode"] = "PREPAID_PENDING"
            shp["payment_link"] = detail = f"https://pay.dellivery.example/{awb}"
        else:  # OPT_OUT
            shp["opted_out"] = True
            detail = ""
        shp["timeline"].append({"at": _now(), "event": schema.TIMELINE_EVENT[action], "detail": detail})

        self.writes.append((api_key, awb, action, body))
        summary = {
            k: shp.get(k) for k in ("awb", "status", "next_attempt", "address", "payment_mode", "opted_out")
        }
        resp = httpx.Response(200, json={**summary, "payment_link": shp.get("payment_link")})
        if idem_key:
            self.idem[(api_key, idem_key)] = resp
        return resp


def _json(req: httpx.Request) -> dict[str, Any]:
    return json.loads(req.content) if req.content else {}


_shared: FakeTMS | None = None


def shared_fake() -> FakeTMS:
    """The one FakeTMS served at /fake-tms and used for "sk_fake_" keys when FAKE_TMS_ENABLED."""
    global _shared
    if _shared is None:
        _shared = FakeTMS()
    return _shared
