"""In-process fake of the (UNVERIFIED) TMS API, as an httpx transport.

Paths and headers come from app/tms/schema.py. Body field names mirror schema.parse_shipment/write_body:
when the real API is known, update schema.py and the wire dicts here together.

Every applied change is appended to `self.writes`, so tests can assert "exactly one change".
"""

import random
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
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
) -> dict[str, Any]:
    """One dataset-shaped NDR event (see docs/data-notes.md)."""
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": brand,
        "reason_code": reason,
        "courier_remark": REMARKS.get(reason, ""),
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


class FakeTMS:
    def __init__(self, honour_idempotency: bool = True, serviceable: Callable[[str], bool] | None = None):
        self.honour_idempotency = honour_idempotency
        self.serviceable = serviceable or (lambda p: len(p) == 6 and p.isdigit() and p[0] != "0")
        self.tenants: dict[str, Tenant] = {}
        self.writes: list[tuple[str, str, Action, dict[str, Any]]] = []  # (api_key, awb, action, body)
        self.requests: list[httpx.Request] = []
        self.faults: list[Fault] = []
        self.idem: dict[tuple[str, str], httpx.Response] = {}
        self.chaos: tuple[random.Random, float] | None = None  # (rng, probability of a random fault)

    # --- setup ---
    def add_tenant(self, api_key: str, events: list[dict[str, Any]]) -> None:
        t = Tenant(events=events)
        for e in events:
            t.shipments[e["awb"]] = {
                "awb": e["awb"],
                "status": "NDR",
                "payment_mode": e["payment_mode"],
                "reattempt": None,
                "address": {**e["address"], "landmark": None},
                "opted_out": False,
            }
        self.tenants[api_key] = t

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
            return httpx.Response(201, json={schema.TENANT_KEY_FIELD: key})

        api_key = request.headers.get(schema.AUTH_HEADER, "")
        tenant = self.tenants.get(api_key)
        if tenant is None:
            return httpx.Response(401, json={"error": {"code": "UNAUTHORIZED", "message": "bad key"}})

        write = next(((a, m) for a, r in WRITE_RES.items() if (m := r.match(path))), None)
        is_write = request.method == schema.WRITE_METHOD and write is not None
        fault = self._take_fault(is_write)
        if fault and fault.kind in PRE_APPLY:
            if fault.kind == "connect_error":
                raise httpx.ConnectError("simulated connect error", request=request)
            headers = (
                {schema.RETRY_AFTER_HEADER: str(fault.retry_after)} if fault.retry_after is not None else {}
            )
            return httpx.Response(int(fault.kind), headers=headers, json={"error": {"code": "FAULT"}})

        if is_write:
            assert write is not None
            resp = self._write(api_key, tenant, write[0], write[1]["awb"], request)
        else:
            resp = self._read(tenant, request)

        if fault and fault.kind == "lost_timeout":
            raise httpx.ReadTimeout("simulated lost response", request=request)
        if fault and fault.kind == "lost_500":
            return httpx.Response(500, json={"error": {"code": "INTERNAL"}})
        if fault and fault.kind == "crash":
            raise SimulatedCrash()
        return resp

    def _read(self, tenant: Tenant, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == schema.NDR_EVENTS_PATH:
            page = int(request.url.params.get("page", 1))
            size = int(request.url.params.get("page_size", schema.PAGE_SIZE))
            events = tenant.events
            if awb := request.url.params.get("awb"):
                events = [e for e in events if e["awb"] == awb]
            chunk = events[(page - 1) * size : page * size]
            return httpx.Response(
                200, json={"data": chunk, "page": page, "has_more": page * size < len(events)}
            )
        if m := SHIPMENT_RE.match(path):
            shp = tenant.shipments.get(m["awb"])
            return httpx.Response(200, json=shp) if shp else _not_found()
        if m := PINCODE_RE.match(path):
            return httpx.Response(
                200, json={"pincode": m["pincode"], "serviceable": self.serviceable(m["pincode"])}
            )
        return _not_found()

    def _write(
        self, api_key: str, tenant: Tenant, action: Action, awb: str, req: httpx.Request
    ) -> httpx.Response:
        idem_key = req.headers.get(schema.IDEMPOTENCY_HEADER)
        if self.honour_idempotency and idem_key and (api_key, idem_key) in self.idem:
            return self.idem[(api_key, idem_key)]
        shp = tenant.shipments.get(awb)
        if shp is None:
            return _not_found()
        body = httpx.Response(200, content=req.content).json() if req.content else {}

        if action is Action.RESCHEDULE:
            shp["reattempt"] = {"date": body["date"], "slot": body["slot"]}
            shp["status"] = "REATTEMPT_SCHEDULED"
        elif action is Action.ADDRESS_UPDATE:
            if not self.serviceable(body["pincode"]):
                return httpx.Response(422, json={"error": {"code": "PINCODE_NOT_SERVICEABLE"}})
            shp["address"].update(line1=body["line1"], landmark=body["landmark"], pincode=body["pincode"])
        elif action is Action.RTO:
            shp["status"] = "RTO_INITIATED"
        elif action is Action.PREPAID_SWITCH:
            shp["payment_mode"] = "PREPAID"
        elif action is Action.OPT_OUT:
            shp["opted_out"] = True

        self.writes.append((api_key, awb, action, body))
        resp = httpx.Response(200, json={"ok": True, "awb": awb})
        if idem_key:
            self.idem[(api_key, idem_key)] = resp
        return resp


def _not_found() -> httpx.Response:
    return httpx.Response(404, json={"error": {"code": "NOT_FOUND"}})


_shared: FakeTMS | None = None


def shared_fake() -> FakeTMS:
    """The one FakeTMS served at /fake-tms and used for "sk_fake_" keys when FAKE_TMS_ENABLED."""
    global _shared
    if _shared is None:
        _shared = FakeTMS()
    return _shared
