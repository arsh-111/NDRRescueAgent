"""TMS reason code (+ courier remark) -> conversation flow. Reason codes: docs/data-notes.md.

Every flow except ADDRESS collects a date + slot for a re-attempt; each also allows RTO (customer declines),
and COD / REFUSED / NOT_ORDERED allow a prepaid switch when the brand permits it.
"""

from app.tms.models import NdrEvent

RESCHEDULE = "reschedule"  # not reachable / asked to come later: date + slot
ADDRESS = "address"  # required: line1 (with house number) + landmark + serviceable pincode
COD = "cod"  # no cash: offer online payment (payment link) or a later slot
REFUSED = "refused"  # refused at door: ask why, no pressure; re-attempt, prepaid or return
NOT_ORDERED = "not_ordered"  # says not ordered: verify lightly, if they insist -> RTO (don't fight)
HANDOFF = "handoff"  # unknown reason code: greet, then hand to the ops desk

FLOW_FOR_REASON = {
    "CUSTOMER_NOT_REACHABLE": RESCHEDULE,
    "FUTURE_DELIVERY_REQUESTED": RESCHEDULE,
    "ADDRESS_ISSUE": ADDRESS,
    "COD_NOT_READY": COD,
    "CUSTOMER_REFUSED": REFUSED,
}
PREPAID_FLOWS = {COD, REFUSED, NOT_ORDERED}


def flow_for(ndr: NdrEvent) -> str:
    if ndr.reason_code == "CUSTOMER_REFUSED" and "not ordered" in (ndr.courier_remark or "").lower():
        return NOT_ORDERED
    return FLOW_FOR_REASON.get(ndr.reason_code, HANDOFF)


def collects_date(flow: str) -> bool:
    return flow not in (ADDRESS, HANDOFF)
