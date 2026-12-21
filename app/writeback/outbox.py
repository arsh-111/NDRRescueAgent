"""Idempotent TMS write-back: durable outbox + idempotency key + read-before-write + verify-after-write (§6).

Loop per row:  read state (+ timeline) -> applied? done : conflict? blocked : in_flight, send once
  - send OK           -> next loop reads state again = verify
  - lost/5xx/timeout  -> next loop reads state first; resends ONLY if the change is not there
  - 429               -> limiter honours Retry-After, then same as above
  - other 4xx         -> failed (permanent, e.g. unserviceable pincode)
A crash at any point leaves the row pending/in_flight; process_pending() resumes it with the same logic.
"""

import asyncio
import hashlib
import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import WritebackOutbox
from app.timeline.service import append
from app.tms import schema
from app.tms.client import TMSClient, TMSError
from app.tms.client import client_for as default_client_for
from app.tms.models import Action, ShipmentState

log = logging.getLogger("app.writeback")

OPEN = ("pending", "in_flight")


def idempotency_key(tenant_fp: str, awb: str, episode_id: str, action: Action | str) -> str:
    return hashlib.sha256(f"{tenant_fp}|{awb}|{episode_id}|{Action(action).value}".encode()).hexdigest()


def tag_for(key: str) -> str:
    """Short marker we put in the reattempt note / RTO reason; the TMS echoes it into the timeline."""
    return f"ndr-agent:{key[:12]}"


def is_applied(action: Action, payload: dict[str, Any], s: ShipmentState, tag: str = "") -> bool:
    """Desired change already present: in the shipment state, or as OUR tagged event in its timeline."""
    if tag and any(t.event == schema.TIMELINE_EVENT[action] and tag in t.detail for t in s.timeline):
        return True
    if action is Action.RESCHEDULE:
        return (
            s.status == schema.STATUS_REATTEMPT
            and s.reattempt is not None
            and (str(s.reattempt.date), s.reattempt.slot) == (payload["date"], payload["slot"])
        )
    if action is Action.ADDRESS_UPDATE:
        a = s.address
        return a is not None and (a.line1, a.landmark, a.city, a.pincode) == tuple(
            payload.get(k) for k in ("line1", "landmark", "city", "pincode")
        )
    if action is Action.RTO:
        return s.rto
    if action is Action.PREPAID_SWITCH:
        return s.payment_mode in schema.PREPAID_MODES
    return s.opted_out  # OPT_OUT


def conflict(action: Action, s: ShipmentState) -> str | None:
    # The TMS itself allows both of these (probed), so this guard is the only protection.
    if action is Action.RTO and s.status == schema.STATUS_REATTEMPT:
        return "rto_over_scheduled_reattempt"  # never RTO over a reschedule without human reconciliation
    if action in (Action.RESCHEDULE, Action.ADDRESS_UPDATE, Action.PREPAID_SWITCH) and s.rto:
        return "shipment_already_rto"
    return None


class Outbox:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        client_for: Callable[[str], TMSClient] = default_client_for,
    ):
        self.sessions = session_factory
        self.client_for = client_for
        # shortcut: in-process locks assume one app process; use a DB row lock if we ever scale out.
        self._locks: dict[str, asyncio.Lock] = {}

    async def enqueue(
        self,
        tenant_fp: str,
        awb: str,
        episode_id: str,
        action: Action,
        payload: dict[str, Any],
        conversation_id: str | None = None,
    ) -> WritebackOutbox:
        """Idempotent: the same (tenant, awb, episode, action) always maps to one row."""
        key = idempotency_key(tenant_fp, awb, episode_id, action)
        async with self.sessions() as s:
            row = WritebackOutbox(
                idempotency_key=key,
                tenant_fp=tenant_fp,
                awb=awb,
                episode_id=episode_id,
                conversation_id=conversation_id,
                action=Action(action).value,
                payload=payload,
            )
            s.add(row)
            try:
                await s.commit()
                return row
            except IntegrityError:
                await s.rollback()
                return (
                    await s.scalars(select(WritebackOutbox).where(WritebackOutbox.idempotency_key == key))
                ).one()

    async def process_pending(
        self, tenant_fp: str | None = None, conversation_id: str | None = None
    ) -> dict[int, str]:
        q = select(WritebackOutbox.id).where(WritebackOutbox.status.in_(OPEN)).order_by(WritebackOutbox.id)
        if tenant_fp:
            q = q.where(WritebackOutbox.tenant_fp == tenant_fp)
        if conversation_id:
            q = q.where(WritebackOutbox.conversation_id == conversation_id)
        async with self.sessions() as s:
            ids = list(await s.scalars(q))
        results = {}
        for row_id in ids:
            try:
                results[row_id] = await self.process(row_id)
            except KeyError:
                log.warning("outbox row=%d skipped: tenant key not registered yet", row_id)
        return results

    async def process(self, row_id: int) -> str:
        async with self.sessions() as s:
            row = await s.get(WritebackOutbox, row_id)
            if row is None:
                raise ValueError(f"no outbox row {row_id}")
            lock = self._locks.setdefault(row.idempotency_key, asyncio.Lock())
        async with lock, self.sessions() as s:
            row = await s.get(WritebackOutbox, row_id)
            assert row is not None
            if row.status not in OPEN:
                return row.status
            return await self._run(s, row)

    async def _run(self, s: AsyncSession, row: WritebackOutbox) -> str:
        client = self.client_for(row.tenant_fp)
        action = Action(row.action)
        ctx: dict[str, Any] = dict(tenant_fp=row.tenant_fp, awb=row.awb, conversation_id=row.conversation_id)

        async def finish(status: str, event: str, **data: Any) -> str:
            row.status = status
            append(s, type=event, action=action.value, attempts=row.attempts, **ctx, **data)
            await s.commit()
            log.info("outbox row=%d awb=%s action=%s -> %s", row.id, row.awb, action.value, status)
            return status

        for loop in range(1, client.max_attempts + 1):
            try:
                state = await client.get_shipment(row.awb)
            except TMSError as e:
                if not e.retryable:
                    return await finish(
                        "failed", "writeback_failed", reason="read_failed", http_status=e.status
                    )
                await asyncio.sleep(client.backoff(loop))
                continue

            if is_applied(action, row.payload, state, tag_for(row.idempotency_key)):
                if row.attempts:  # we sent it at some point (maybe before a crash): it landed
                    return await finish("done", "writeback_verified")
                return await finish("skipped", "writeback_skipped_already_applied")
            if reason := conflict(action, state):
                return await finish("blocked", "writeback_failed", reason=reason)

            row.status = "in_flight"
            row.attempts += 1
            append(s, type="writeback_attempted", action=action.value, attempt=row.attempts, **ctx)
            await s.commit()  # durable BEFORE sending, so a crash is recoverable

            try:
                key = row.idempotency_key
                await client.write(action, row.awb, row.payload, key, tag_for(key))
            except TMSError as e:
                if not e.retryable:
                    return await finish(
                        "failed", "writeback_failed", reason=e.code or "rejected", http_status=e.status
                    )
                row.last_error = str(e)
                await s.commit()
                await asyncio.sleep(client.backoff(loop))
            # success or unknown result: loop back and read state (verify) before anything else

        return await finish("failed", "writeback_failed", reason="exhausted_attempts")
