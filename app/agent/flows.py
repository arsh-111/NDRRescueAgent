"""TMS reason code (+ courier remark) -> conversation flow. Reason codes from docs/data-notes.md."""

from app.tms.models import NdrEvent

RESCHEDULE = "reschedule"  # required: date + slot
ADDRESS = "address"  # required: line1 (with house number) + landmark + serviceable pincode
HANDOFF = "handoff"  # not automated yet (session 4): greet, then hand to the ops desk

FLOW_FOR_REASON = {
    "CUSTOMER_NOT_REACHABLE": RESCHEDULE,
    "FUTURE_DELIVERY_REQUESTED": RESCHEDULE,
    "ADDRESS_ISSUE": ADDRESS,
    # session 4: CUSTOMER_REFUSED (+ "not ordered" sub-flow), COD_NOT_READY (prepaid switch)
}


def flow_for(ndr: NdrEvent) -> str:
    return FLOW_FOR_REASON.get(ndr.reason_code, HANDOFF)
