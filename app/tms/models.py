"""Domain models for TMS data, in OUR names. Wire format lives only in app/tms/schema.py.

NdrEvent mirrors the seeded dataset (data/ndr_events.jsonl); verified identical to the sandbox feed.
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

Slot = Literal["morning", "afternoon", "evening"]


class Customer(BaseModel):
    name: str
    phone: str
    preferred_language: str | None = None


class Address(BaseModel):
    line1: str
    city: str | None = None
    pincode: str
    landmark: str | None = None


class Item(BaseModel):
    sku: str
    name: str
    qty: int = 1


class NdrEvent(BaseModel):
    ndr_id: str
    awb: str
    brand: str
    reason_code: str
    courier_remark: str | None = None
    attempt_no: int
    attempted_at: datetime
    payment_mode: str
    cod_amount: int | None = None
    customer: Customer
    address: Address
    items: list[Item] = []


class Reattempt(BaseModel):
    date: date
    slot: Slot


class TimelineEntry(BaseModel):
    at: datetime
    event: str
    detail: str = ""


class ShipmentState(BaseModel):
    awb: str
    status: str = ""
    reattempt: Reattempt | None = None  # wire: next_attempt (kept after an RTO, so check status too)
    address: Address | None = None
    payment_mode: str = "COD"
    opted_out: bool = False
    timeline: list[TimelineEntry] = []

    @property
    def rto(self) -> bool:
        return self.status == "RTO_CONFIRMED"


class Action(StrEnum):
    RESCHEDULE = "reschedule"
    ADDRESS_UPDATE = "address_update"
    RTO = "rto"
    PREPAID_SWITCH = "prepaid_switch"
    OPT_OUT = "opt_out"
