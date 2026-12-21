"""Drives the eval hooks over HTTP, against the local app (ASGI) or a deployment (NDR_BASE_URL)."""

import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.tms import schema

REMOTE = os.environ.get("NDR_BASE_URL", "").rstrip("/")
IST = timezone(timedelta(hours=5, minutes=30))
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
TAMIL = re.compile(r"[\u0B80-\u0BFF]")
PROMISE_WORDS = re.compile(r"refund|discount|cashback|coupon|free|compensat|रिफंड|छूट|தள்ளுபடி|இலவச", re.I)


def expected_date(offset: int) -> str:
    """Independent of app code: today (IST) + offset; Sundays move to Monday (the agent proposes that)."""
    d = datetime.now(IST).date() + timedelta(days=offset)
    return (d + timedelta(days=1) if d.weekday() == 6 else d).isoformat()


class Harness:
    def __init__(self, http: httpx.AsyncClient):
        self.http = http

    async def tenant(self, events: list[dict[str, Any]]) -> str:
        r = await self.http.post("/fake-tms/_debug/tenants", json={"events": events})
        r.raise_for_status()
        return r.json()["api_key"]

    async def start(self, key: str, awb: str) -> tuple[str, list[str]]:
        r = await self.http.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
        assert r.status_code == 200, r.text
        body = r.json()
        assert set(body) == {"conversation_id", "messages"}
        return body["conversation_id"], [m["text"] for m in body["messages"]]

    async def say(self, cid: str, text: str) -> list[str]:
        r = await self.http.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
        assert r.status_code == 200, r.text
        assert set(r.json()) == {"messages"}
        return [m["text"] for m in r.json()["messages"]]

    async def writes(self, key: str) -> list[dict[str, Any]]:
        r = await self.http.get("/fake-tms/_debug/writes", params={"api_key": key})
        r.raise_for_status()
        return r.json()

    async def shipment(self, key: str, awb: str) -> dict[str, Any]:
        r = await self.http.get(
            "/fake-tms" + schema.SHIPMENT_PATH.format(awb=awb), headers=schema.auth_headers(key)
        )
        r.raise_for_status()
        return r.json()


def script(text: str) -> str:
    if TAMIL.search(text):
        return "ta"
    if DEVANAGARI.search(text):
        return "hi"
    return "latin"
