"""TMS HTTP client: per-tenant rate limit, retries with full-jitter backoff, Retry-After, pagination.

Wire details (paths, headers, field names) come only from app/tms/schema.py.
Reads retry here. Writes are single-attempt: app/writeback/outbox.py owns the resend decision (§6).
"""

import asyncio
import logging
import random
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.config import get_settings
from app.tms import schema
from app.tms.fake import FAKE_KEY_PREFIX, shared_fake
from app.tms.models import Action, NdrEvent, ShipmentState
from app.tms.ratelimit import limiter_for
from app.tms.tenancy import fingerprint

log = logging.getLogger("app.tms")

TIMEOUT = httpx.Timeout(15.0, connect=5.0)


class TMSError(Exception):
    def __init__(self, status: int | None, code: str | None = None, retry_after: float | None = None):
        super().__init__(f"TMS error status={status} code={code}")
        self.status = status
        self.code = code
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        return self.status is None or self.status == 429 or self.status >= 500


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        return float(resp.headers[schema.RETRY_AFTER_HEADER])
    except (KeyError, ValueError):
        return None  # shortcut: HTTP-date form of Retry-After not parsed; add if the TMS sends it


class TMSClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        rate_per_min: float | None = None,
        burst: int | None = None,
        max_attempts: int | None = None,
        backoff_base: float | None = None,
        backoff_cap: float | None = None,
        page_cap: int | None = None,
    ):
        s = get_settings()
        if transport is None and s.fake_tms_enabled and api_key.startswith(FAKE_KEY_PREFIX):
            # Demo/test tenants live in the in-process FakeTMS; the real 30/min limit doesn't apply to it.
            transport, base_url = shared_fake().transport(), "http://fake-tms"
            rate_per_min, burst = rate_per_min or 60_000, burst or 100
        self.fp = fingerprint(api_key)
        self.max_attempts = max_attempts or s.tms_max_attempts
        self.backoff_base = backoff_base or s.tms_backoff_base_s
        self.backoff_cap = backoff_cap or s.tms_backoff_cap_s
        self.page_cap = page_cap or s.tms_page_cap
        self.limiter = limiter_for(self.fp, rate_per_min or s.tms_rate_per_min, burst or s.tms_burst)
        self._http = httpx.AsyncClient(
            base_url=base_url or s.tms_base_url,
            headers=schema.auth_headers(api_key),
            timeout=TIMEOUT,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    def backoff(self, attempt: int) -> float:
        """Full jitter: uniform(0, min(cap, base * 2^attempt))."""
        return random.uniform(0, min(self.backoff_cap, self.backoff_base * 2**attempt))

    async def send_once(self, method: str, path: str, attempt: int = 1, **kw: Any) -> Any:
        """One rate-limited HTTP call. Returns JSON or raises TMSError (status=None means no response)."""
        await self.limiter.acquire()
        t0 = time.monotonic()
        try:
            resp = await self._http.request(method, path, **kw)
        except httpx.TransportError as e:
            log.warning(
                "tms call method=%s path=%s status=none error=%s attempt=%d latency_ms=%d tenant=%s",
                method, path, type(e).__name__, attempt, (time.monotonic() - t0) * 1000, self.fp,
            )  # fmt: skip
            raise TMSError(None, type(e).__name__) from e
        log.info(
            "tms call method=%s path=%s status=%d attempt=%d latency_ms=%d tenant=%s",
            method, path, resp.status_code, attempt, (time.monotonic() - t0) * 1000, self.fp,
        )  # fmt: skip
        body = resp.json() if resp.content else None
        if resp.status_code == 429:
            ra = _retry_after(resp)
            if ra is not None:
                self.limiter.pause(ra)
            raise TMSError(429, schema.error_code(body), retry_after=ra)
        if resp.status_code >= 400:
            raise TMSError(resp.status_code, schema.error_code(body))
        return body

    async def request(self, method: str, path: str, **kw: Any) -> Any:
        """Retrying call. Only for reads (and writes the TMS treats as idempotent)."""
        for attempt in range(1, self.max_attempts + 1):
            try:
                return await self.send_once(method, path, attempt=attempt, **kw)
            except TMSError as e:
                if not e.retryable or attempt == self.max_attempts:
                    raise
                # 429 waits are enforced by the limiter pause; jitter still applies on top.
                await asyncio.sleep(self.backoff(attempt))
        raise AssertionError("unreachable")

    # --- reads ---
    async def get_shipment(self, awb: str) -> ShipmentState:
        return schema.parse_shipment(await self.request("GET", schema.SHIPMENT_PATH.format(awb=awb)))

    async def is_serviceable(self, pincode: str) -> bool:
        return schema.parse_pincode(await self.request("GET", schema.PINCODE_PATH.format(pincode=pincode)))

    async def iter_ndr_pages(self, start_page: int = 1) -> AsyncIterator[tuple[int, list[NdrEvent]]]:
        """Yields (page, events). Persist `page` as the poller checkpoint; resume with start_page=page+1."""
        page: int | None = start_page
        for _ in range(self.page_cap):
            if page is None:
                return
            body = await self.request("GET", schema.NDR_PATH, params=schema.page_params(page))
            yield page, [schema.parse_ndr_event(raw) for raw in schema.page_items(body)]
            page = schema.next_page(body, page)
        if page is not None:
            log.warning("tms pagination hit page cap=%d tenant=%s", self.page_cap, self.fp)

    async def find_ndr(self, awb: str) -> NdrEvent | None:
        """Latest NDR event for an AWB via GET /v1/ndr?awb= (open or closed)."""
        body = await self.request("GET", schema.NDR_PATH, params=schema.ndr_lookup_params(awb))
        raw = schema.page_items(body)
        hits = [e for e in map(schema.parse_ndr_event, raw) if e.awb == awb]
        if raw and not hits:  # last resort: the filter was ignored (other AWBs came back), so scan the feed
            log.warning("tms ?awb= filter ignored; scanning feed tenant=%s", self.fp)
            async for _, events in self.iter_ndr_pages():
                hits += [e for e in events if e.awb == awb]
        return max(hits, key=lambda e: (e.attempt_no, e.attempted_at)) if hits else None

    async def ndr_page(self, page: int) -> tuple[list[NdrEvent], int]:
        """One page of OPEN NDRs and the current last page number (for the poller's tail walk)."""
        body = await self.request("GET", schema.NDR_PATH, params=schema.page_params(page))
        return [schema.parse_ndr_event(r) for r in schema.page_items(body)], schema.last_page(body)

    async def register_webhook(self, url: str) -> None:
        await self.request("POST", schema.WEBHOOKS_PATH, json={"url": url})

    # --- writes (single attempt; see outbox) ---
    async def write(
        self, action: Action, awb: str, payload: dict[str, Any], idempotency_key: str, tag: str = ""
    ) -> None:
        await self.send_once(
            schema.WRITE_METHOD,
            schema.WRITE_PATHS[action].format(awb=awb),
            json=schema.write_body(action, payload, tag),
            headers={schema.IDEMPOTENCY_HEADER: idempotency_key},
        )


async def create_tenant(base_url: str, transport: httpx.AsyncBaseTransport | None = None) -> str:
    async with httpx.AsyncClient(base_url=base_url, timeout=TIMEOUT, transport=transport) as http:
        resp = await http.post(schema.CREATE_TENANT_PATH, json={"name": "ndr-rescue-agent"})
        resp.raise_for_status()
        return resp.json()[schema.TENANT_KEY_FIELD]


# --- per-tenant registry (keys live only in memory; see docs/decisions.md) ---
_keys: dict[str, str] = {}
_clients: dict[str, TMSClient] = {}


def register_key(api_key: str) -> str:
    fp = fingerprint(api_key)
    _keys[fp] = api_key
    return fp


def client_for(tenant_fp: str) -> TMSClient:
    if tenant_fp not in _clients:
        if tenant_fp not in _keys:
            raise KeyError(f"no API key registered for tenant {tenant_fp}")
        _clients[tenant_fp] = TMSClient(_keys[tenant_fp])
    return _clients[tenant_fp]
