"""Conversation state machine. Owns control flow; the LLM (if any) only fills `Nlu`.

Stages:  collect --(all required slots valid)--> confirm --(explicit yes)--> write-back --> done
         done --(customer changes something)--> collect (revision += 1, new idempotency episode)
Terminal statuses: closed_opt_out, closed_abuse (no replies after). Takeover: agent stays silent.
"""

import asyncio
import contextlib
import copy
import hashlib
import logging
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent import flows, guards, responder
from app.agent.language import LANGS, detect
from app.agent.nlu import Nlu, understand
from app.agent.validators import (
    SLOTS,
    check_reattempt,
    city_for_pincode,
    is_valid_pincode,
    now_ist,
    pincode_matches_city,
)
from app.brands import config as brands
from app.config import get_settings
from app.db.models import Conversation, Message, NdrEvent, OptOut, Shipment, utcnow
from app.db.session import SessionLocal
from app.llm.base import LLMClient, get_llm
from app.timeline.service import append
from app.tms.client import TMSClient, TMSError
from app.tms.client import client_for as default_client_for
from app.tms.models import Action
from app.tms.models import NdrEvent as TmsNdr
from app.voice import twilio as voice
from app.writeback.outbox import Outbox

log = logging.getLogger("app.agent")

CLOSED = {"closed_opt_out", "closed_abuse"}


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite hands datetimes back naive


def phone_hash(tenant_fp: str, phone: str) -> str:
    return hashlib.sha256(f"{tenant_fp}|{re.sub(r'\D', '', phone)[-10:]}".encode()).hexdigest()[:32]


class Orchestrator:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession] = SessionLocal,
        outbox: Outbox | None = None,
        client_for=default_client_for,
        llm: LLMClient | None = None,
    ):
        self.sessions = sessions
        self.client_for = client_for
        self.outbox = outbox or Outbox(sessions, client_for)
        self.llm = llm
        self._locks: dict[str, asyncio.Lock] = {}
        self._bg: set[asyncio.Task[str]] = set()  # write-backs that outlived the eval path's bounded wait

    # --- start ---------------------------------------------------------------------------------------
    async def start(self, tenant_fp: str, ndr: TmsNdr) -> tuple[str, list[str]]:
        phash = phone_hash(tenant_fp, ndr.customer.phone)
        async with self.sessions() as s:
            ndr_row = await self._upsert(s, tenant_fp, ndr, phash)
            lang = ndr.customer.preferred_language if ndr.customer.preferred_language in LANGS else "en"
            lang = brands.brand(ndr.brand).language(lang)
            flow = flows.flow_for(ndr)
            conv = Conversation(
                id=str(uuid.uuid4()), tenant_fp=tenant_fp, awb=ndr.awb, language=lang, ndr_event_id=ndr_row.id
            )
            conv.state = {
                "flow": flow,
                "stage": "collect",
                "ndr_id": ndr.ndr_id,
                "reason_code": ndr.reason_code,
                "remark": ndr.courier_remark,
                "brand": ndr.brand,
                "item": ndr.items[0].name if ndr.items else "",
                "city": ndr.address.city,
                "name": ndr.customer.name.split()[0] if ndr.customer.name else "",
                "full_name": ndr.customer.name,  # PII: only used to mask LLM input
                "orig_line1": ndr.address.line1,
                "phone_hash": phash,
                "slots": {},
                "revision": 0,
                "unclear": 0,
            }
            s.add(conv)
            ctx = self._ctx(conv)
            append(s, type="conversation_started", flow=flow, reason_code=ndr.reason_code, **ctx)

            if get_settings().opt_out_scope == "phone" and await s.scalar(
                select(OptOut.id).where(OptOut.tenant_fp == tenant_fp, OptOut.phone_hash == phash)
            ):
                conv.status = "closed_opt_out"
                append(s, type="opt_out_blocked", **ctx)
                await s.commit()
                return conv.id, []

            st = conv.state
            values = dict(
                name=st["name"], brand=st["brand"], item=st["item"], tone=brands.brand(st["brand"]).tone
            )
            if flow == flows.ADDRESS:
                problem = responder.ADDRESS_PROBLEM.get(st["remark"] or "", responder.ADDRESS_PROBLEM_DEFAULT)
                text = responder.render("greet_address", lang, problem=problem[lang], **values)
            elif flow == flows.COD:
                key = "greet_cod" if self._prepaid_ok(st) else "greet_cod_later"  # brand may disable prepaid
                text = responder.render(key, lang, amount=str(ndr.cod_amount or ""), **values)
            elif flow == flows.REFUSED:
                opt = responder.render("prepaid_option", lang) if self._prepaid_ok(st) else ""
                text = responder.render("greet_refused", lang, prepaid_option=opt, **values)
            elif flow == flows.NOT_ORDERED:
                text = responder.render("greet_not_ordered", lang, **values)
            elif flow == flows.RESCHEDULE:
                text = responder.render("greet_reschedule", lang, **values)
            else:
                conv.status = "needs_human"
                append(s, type="handoff_requested", reason="flow_not_automated", **ctx)
                text = responder.render("greet_handoff", lang, **values)
            out = self._send(s, conv, [text])
            await s.commit()
            return conv.id, out

    async def _upsert(self, s: AsyncSession, tenant_fp: str, ndr: TmsNdr, phash: str) -> NdrEvent:
        shp = await s.scalar(select(Shipment).where(Shipment.tenant_fp == tenant_fp, Shipment.awb == ndr.awb))
        if shp is None:
            shp = Shipment(tenant_fp=tenant_fp, awb=ndr.awb)
            s.add(shp)
        shp.brand, shp.city, shp.pincode = ndr.brand, ndr.address.city, ndr.address.pincode
        shp.payment_mode, shp.cod_amount, shp.phone_hash = ndr.payment_mode, ndr.cod_amount, phash
        shp.raw = ndr.model_dump(mode="json")
        q = select(NdrEvent).where(NdrEvent.tenant_fp == tenant_fp, NdrEvent.ndr_id == ndr.ndr_id)
        row = await s.scalar(q)
        if row is None:
            row = NdrEvent(
                tenant_fp=tenant_fp,
                ndr_id=ndr.ndr_id,
                awb=ndr.awb,
                reason_code=ndr.reason_code,
                courier_remark=ndr.courier_remark,
                attempt_no=ndr.attempt_no,
                attempted_at=ndr.attempted_at,
                raw=ndr.model_dump(mode="json"),
            )
            s.add(row)
            await s.flush()  # assigns row.id for the conversation link
            append(s, type="ndr_received", tenant_fp=tenant_fp, awb=ndr.awb, reason_code=ndr.reason_code)
        return row

    async def ingest(self, tenant_fp: str, ndr: TmsNdr) -> str | None:
        """Poller / webhook entry: one conversation per NDR episode, deduped on ndr_id across both sources."""
        async with self._locks.setdefault(f"ingest:{tenant_fp}", asyncio.Lock()):
            async with self.sessions() as s:
                q = select(NdrEvent.id).where(NdrEvent.tenant_fp == tenant_fp, NdrEvent.ndr_id == ndr.ndr_id)
                if await s.scalar(q):
                    return None
            cid, _ = await self.start(tenant_fp, ndr)
            return cid

    # --- reminders -------------------------------------------------------------------------------------
    async def tick(self, now: datetime | None = None) -> dict[str, int]:
        """One reminder after REMINDER_AFTER_MINUTES of customer silence; never a second one. Still silent one
        window after our last message -> needs_human (hand to the desk; never auto-RTO)."""
        now = now or utcnow()
        window = timedelta(minutes=get_settings().reminder_after_minutes)
        counts = {"reminded": 0, "handed_off": 0, "called": 0}
        to_call: list[str] = []
        async with self.sessions() as s:
            q = select(Conversation).where(Conversation.status == "open", Conversation.taken_over.is_(False))
            for conv in list(await s.scalars(q)):
                last = (
                    await s.execute(
                        select(Message.direction, Message.created_at)
                        .where(Message.conversation_id == conv.id)
                        .order_by(Message.id.desc())
                        .limit(1)
                    )
                ).first()
                if last is None or last.direction != "out" or now - _aware(last.created_at) < window:
                    continue  # the customer spoke last, or it's too soon
                ctx, st = self._ctx(conv), conv.state
                if conv.reminder_sent_at is None:
                    conv.reminder_sent_at = now
                    append(s, type="reminder_sent", **ctx)
                    text = responder.render(
                        "reminder", conv.language or "en", name=st["name"], brand=st["brand"]
                    )
                    self._send(s, conv, [text])
                    counts["reminded"] += 1
                elif voice.ready() and flows.collects_date(st["flow"]) and "voice_call_at" not in st:
                    # One phone call before giving up; the desk gets it one window later if still unresolved.
                    conv.state = {**st, "voice_call_at": now.isoformat()}
                    to_call.append(conv.id)
                elif "voice_call_at" in st and now - datetime.fromisoformat(st["voice_call_at"]) < window:
                    continue  # the call is (or just was) in progress
                else:
                    conv.status = "needs_human"
                    append(s, type="handoff_requested", reason="no_reply_after_reminder", **ctx)
                    counts["handed_off"] += 1
            await s.commit()
        for cid in to_call:
            with contextlib.suppress(voice.VoiceError):
                await self.call_customer(cid)
                counts["called"] += 1
        return counts

    async def call_customer(self, conversation_id: str) -> str:
        """Phones the customer (Twilio). The number is read from the TMS at call time: we never store it."""
        async with self.sessions() as s:
            conv = await s.get(Conversation, conversation_id)
            if conv is None:
                raise KeyError(conversation_id)
            ctx = self._ctx(conv)
        if not voice.ready():
            raise voice.VoiceError("voice calls are not configured")
        if conv.status != "open" or conv.taken_over:
            raise voice.VoiceError(f"conversation is {conv.status}")
        try:
            ndr = await self.client_for(conv.tenant_fp).find_ndr(conv.awb)
            if ndr is None or not ndr.customer.phone:
                raise voice.VoiceError("no phone number on the NDR")
            sid = await voice.place_call(ndr.customer.phone, conversation_id)
        except (voice.VoiceError, TMSError, httpx.HTTPError) as e:
            async with self.sessions() as s:
                append(s, type="voice_call_failed", error=str(e)[:200], **ctx)
                await s.commit()
            raise voice.VoiceError(str(e)) from e
        async with self.sessions() as s:
            append(s, type="voice_call_placed", call_sid=sid, **ctx)  # the SID, never the number
            await s.commit()
        return sid

    # --- one customer message --------------------------------------------------------------------------
    async def handle(self, conversation_id: str, text: str) -> list[str]:
        lock = self._locks.setdefault(conversation_id, asyncio.Lock())
        async with lock, self.sessions() as s:
            conv = await s.get(Conversation, conversation_id)
            if conv is None:
                raise KeyError(conversation_id)
            ctx = self._ctx(conv)
            msg = Message(conversation_id=conv.id, direction="in", sender="customer", text=text)
            s.add(msg)
            append(s, type="message_in", chars=len(text), **ctx)
            if conv.status in CLOSED or conv.taken_over:
                await s.commit()
                return []

            lang = brands.brand((conv.state or {}).get("brand", "")).language(detect(text, conv.language))
            if lang != conv.language:
                append(s, type="language_detected", language=lang, previous=conv.language, **ctx)
                conv.language = lang

            st: dict[str, Any] = {**conv.state, "slots": dict(conv.state.get("slots", {}))}
            if guards.is_stop(text):
                return await self._opt_out(s, conv, st)

            nlu, usage = await understand(
                text,
                self.llm,
                expect_address=st["flow"] == flows.ADDRESS,
                context=f"Flow: {st['flow']}. Stage: {st['stage']}.",
                known_name=st.get("full_name") or st.get("name"),
                known_address=st.get("orig_line1"),
                missing=self._missing(st),
            )
            msg.nlu = nlu.model_dump()
            if usage:
                append(
                    s,
                    type="llm_call",
                    provider=usage.provider,
                    model=usage.model,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cost_inr=usage.cost_inr,
                    paid_equiv_inr=usage.paid_equiv_inr,
                    **ctx,
                )
            replies = await self._step(s, conv, st, nlu)
            conv.state = copy.deepcopy(st)  # new object, so SQLAlchemy sees the JSON change
            out = self._send(s, conv, replies)
            await s.commit()
            return out

    async def _step(self, s: AsyncSession, conv: Conversation, st: dict[str, Any], nlu: Nlu) -> list[str]:
        L, ctx = conv.language or "en", self._ctx(conv)
        brand = st["brand"]
        if nlu.abuse:
            conv.status = "closed_abuse"
            append(s, type="closed_abuse", **ctx)
            return [responder.render("abuse_close", L, contact=brands.brand(brand).contact)]
        if st["flow"] == flows.HANDOFF or nlu.wants_human:
            first = not st.get("handoff")
            st["handoff"] = True
            conv.status = "needs_human"
            if first:
                append(
                    s, type="handoff_requested", reason="customer_asked" if nlu.wants_human else "flow", **ctx
                )
            return [responder.render("handoff", L)] if first else []

        pre: list[str] = []
        if nlu.promise_ask:
            append(s, type="promise_ask_declined", **ctx)
            pre.append(responder.render("no_promise", L, brand=brand, contact=brands.brand(brand).contact))
        if nlu.clock and nlu.clock_hour is not None and flows.collects_date(st["flow"]):
            open_h, close_h = min(v[0] for v in SLOTS.values()), max(v[1] for v in SLOTS.values())
            if not open_h <= nlu.clock_hour < close_h:  # "8 am": say so, then propose the nearest window
                early = nlu.clock_hour < open_h
                pre.append(
                    responder.render(
                        "time_too_early" if early else "time_too_late",
                        L,
                        time=nlu.clock,
                        slot=responder.slot_label("morning" if early else "evening", L),
                    )
                )

        relevant = self._relevant_slots(st, nlu)
        if st["stage"] == "done":
            if not (nlu.decline or relevant):
                return pre or [responder.render("after_done", L)]
            st["revision"] += 1
            st["stage"] = "collect"
            append(s, type="outcome_change_requested", revision=st["revision"], **ctx)

        if st["stage"] == "confirm":
            proposal = st["proposal"]
            if nlu.decline and proposal["kind"] != "rto":
                return pre + self._propose(s, conv, st, {"kind": "rto"})
            insisting = nlu.decline or (nlu.not_ordered and st["flow"] == flows.NOT_ORDERED)
            if proposal["kind"] == "rto" and insisting and not relevant:
                return pre + await self._commit(s, conv, st)  # "I really didn't order it": don't fight
            if not relevant and nlu.affirm and not nlu.deny:
                return pre + await self._commit(s, conv, st)
            if not relevant and nlu.deny:
                st["stage"], st["proposal"] = "collect", None
                return pre + [responder.render("what_to_change", L)]
            if not relevant and pre:
                return pre + [self._proposal_text(st, L)]
            if not relevant:
                return self._unclear(st, L, nlu, repeat=self._proposal_text(st, L))
            st["stage"], st["proposal"] = "collect", None  # new details: re-validate and re-propose

        if nlu.decline:
            return pre + self._propose(s, conv, st, {"kind": "rto"})
        if nlu.prepaid and self._prepaid_ok(st) and not (nlu.date or nlu.slot):
            return pre + self._propose(s, conv, st, {"kind": "prepaid"})
        if pre and not relevant:
            return pre  # the no-promise reply already offers a re-attempt or a return
        sl = st["slots"]
        if (
            nlu.deny
            and not relevant
            and sl.get("pincode")
            and sl.get("pincode") == st.get("city_checked_pin")
        ):
            sl["pincode"] = None  # "no" to "is pincode X right?"
        self._merge(st, nlu)
        if nlu.too_far and flows.collects_date(st["flow"]) and not relevant:
            return pre + [responder.render("date_too_far", L)]
        if not (relevant or nlu.affirm or nlu.deny or nlu.promise_ask):
            missing = self._address_missing(sl) if st["flow"] == flows.ADDRESS else []
            if missing and (nlu.date or nlu.slot):  # a day/time on an address NDR: the address comes first
                return [responder.render("address_first", L, missing=responder.missing_fields(missing, L))]
            return self._unclear(st, L, nlu, repeat=await self._advance(s, conv, st, quiet=True))
        return pre + [t for t in [await self._advance(s, conv, st)] if t]

    # --- slot handling ---------------------------------------------------------------------------------
    def _relevant_slots(self, st: dict[str, Any], nlu: Nlu) -> bool:
        if flows.collects_date(st["flow"]):
            return bool(nlu.date or nlu.slot or (nlu.prepaid and self._prepaid_ok(st)))
        return bool(nlu.line1 or nlu.landmark or nlu.pincode)

    @staticmethod
    def _missing(st: dict[str, Any]) -> list[str]:
        """Required slots still unknown (none while confirming: a yes/no is enough)."""
        if st["stage"] != "collect":
            return []
        sl = st["slots"]
        fields = ("date", "slot") if flows.collects_date(st["flow"]) else ("line1", "landmark", "pincode")
        return [f for f in fields if not sl.get(f)]

    @staticmethod
    def _prepaid_ok(st: dict[str, Any]) -> bool:
        return st["flow"] in flows.PREPAID_FLOWS and brands.brand(st["brand"]).allow_prepaid

    def _merge(self, st: dict[str, Any], nlu: Nlu) -> None:
        sl = st["slots"]
        if flows.collects_date(st["flow"]):
            sl["date"] = nlu.date or sl.get("date")
            sl["slot"] = nlu.slot or sl.get("slot")
            return
        if nlu.line1:
            old = sl.get("line1") or ""
            # "Flat 302" after "Shanti Apartments" (no number yet): combine instead of replacing.
            if old and not re.search(r"\d", old) and re.search(r"\d", nlu.line1) and "," not in nlu.line1:
                sl["line1"] = f"{nlu.line1}, {old}"
            else:
                sl["line1"] = nlu.line1
        if nlu.landmark:
            sl["landmark"] = nlu.landmark
        if nlu.pincode:
            sl["pincode"] = nlu.pincode

    async def _advance(
        self, s: AsyncSession, conv: Conversation, st: dict[str, Any], quiet: bool = False
    ) -> str:
        """Next question, or a proposal (moves to confirm). quiet=True: only return the pending question."""
        L, sl = conv.language or "en", st["slots"]
        if flows.collects_date(st["flow"]):
            d, slot = sl.get("date"), sl.get("slot")
            if d and slot and not quiet:
                problem, suggestion = check_reattempt(date.fromisoformat(d), slot, now_ist())
                note = ""
                if problem == "too_far" or (problem and suggestion is None):
                    sl["date"] = None
                    return responder.render("date_too_far", L)
                if problem:
                    sl["date"] = suggestion.isoformat() if suggestion else None
                    note = responder.render("date_sunday" if problem == "sunday" else "date_past", L) + " "
                return (
                    note
                    + self._propose(s, conv, st, {"kind": "reschedule", "date": sl["date"], "slot": slot})[0]
                )
            if d and not slot:
                return responder.render("ask_slot", L, date=responder.fmt_date(date.fromisoformat(d), L))
            if slot and not d:
                return responder.render("ask_date", L, slot=responder.slot_label(slot, L))
            return responder.render("ask_date_slot", L)

        # address
        missing = self._address_missing(sl)
        line1, landmark, pin = sl.get("line1"), sl.get("landmark"), sl.get("pincode")
        if pin and not is_valid_pincode(pin):
            sl["pincode"] = None
            return responder.render("pincode_invalid", L, pincode=pin)
        if missing:
            return responder.render("ask_address_missing", L, missing=responder.missing_fields(missing, L))
        if quiet:
            return self._proposal_text(st, L) if st.get("proposal") else ""
        if pincode_matches_city(pin, st["city"]) is False and st.get("city_checked_pin") != pin:
            st["city_checked_pin"] = pin  # ask once; a "yes" (or the same pin again) accepts it
            return responder.render("pincode_city_check", L, pincode=pin, city=st["city"])
        if not await self._serviceable(conv.tenant_fp, pin):
            sl["pincode"] = None
            return responder.render("pincode_unserviceable", L, pincode=pin)
        return self._propose(
            s, conv, st, {"kind": "address", "line1": line1, "landmark": landmark, "pincode": pin}
        )[0]

    @staticmethod
    def _address_missing(sl: dict[str, Any]) -> list[str]:
        line1 = sl.get("line1")
        missing = ["line1"] if not line1 else [] if re.search(r"\d", line1) else ["house_number"]
        return missing + [f for f in ("landmark", "pincode") if not sl.get(f)]

    async def _serviceable(self, tenant_fp: str, pin: str) -> bool:
        try:
            client: TMSClient = self.client_for(tenant_fp)
            return await client.is_serviceable(pin)
        except (TMSError, KeyError):
            return True  # can't check now; the TMS rejects unserviceable pincodes on write anyway

    def _propose(self, s: AsyncSession, conv: Conversation, st: dict[str, Any], proposal: dict) -> list[str]:
        st["stage"], st["proposal"] = "confirm", proposal
        append(s, type="outcome_proposed", revision=st["revision"], **proposal, **self._ctx(conv))
        return [self._proposal_text(st, conv.language or "en")]

    def _proposal_text(self, st: dict[str, Any], L: str) -> str:
        p = st["proposal"]
        if p["kind"] == "reschedule":
            return responder.render(
                "confirm_reschedule",
                L,
                date=responder.fmt_date(date.fromisoformat(p["date"]), L),
                slot=responder.slot_label(p["slot"], L),
            )
        if p["kind"] == "address":
            return responder.render(
                "confirm_address", L, **{k: p[k] for k in ("line1", "landmark", "pincode")}
            )
        if p["kind"] == "prepaid":
            return responder.render("confirm_prepaid", L)
        return responder.render("confirm_rto", L, brand=st["brand"])

    def _unclear(self, st: dict[str, Any], L: str, nlu: Nlu, repeat: str) -> list[str]:
        st["unclear"] = st.get("unclear", 0) + 1
        opener = "identity" if nlu.asks_who else "redirect" if nlu.off_topic else "not_understood"
        out = [responder.render(opener, L, brand=st["brand"]) + (" " + repeat if repeat else "")]
        if st["unclear"] >= 2 and not st.get("offered_human"):
            st["offered_human"] = True
            out.append(responder.render("offer_human", L))
        return out

    # --- write-back ------------------------------------------------------------------------------------
    async def _commit(self, s: AsyncSession, conv: Conversation, st: dict[str, Any]) -> list[str]:
        L, p, ctx = conv.language or "en", st["proposal"], self._ctx(conv)
        if p["kind"] == "reschedule":
            action, payload = Action.RESCHEDULE, {"date": p["date"], "slot": p["slot"]}
        elif p["kind"] == "address":
            city = city_for_pincode(p["pincode"]) or st["city"]  # TMS keeps the OLD city if we omit it
            payload = {**{k: p[k] for k in ("line1", "landmark", "pincode")}, "city": city}
            action = Action.ADDRESS_UPDATE
        elif p["kind"] == "prepaid":
            action, payload = Action.PREPAID_SWITCH, {"mode": "prepaid"}
        else:
            reason = "not_ordered" if st["flow"] == flows.NOT_ORDERED else "customer_declined"
            action, payload = Action.RTO, {"reason": reason}
        append(s, type="outcome_confirmed", revision=st["revision"], **p, **ctx)
        conv.state = copy.deepcopy(st)
        await s.commit()  # release the SQLite write lock before the outbox opens its own session

        row = await self.outbox.enqueue(
            conv.tenant_fp, conv.awb, f"{st['ndr_id']}#r{st['revision']}", action, payload, conv.id
        )
        try:
            status = await self._await_write(row.id)
        except TimeoutError:
            status = "pending"
        except Exception:  # noqa: BLE001 -- never lose the customer's reply over a write-back error
            log.exception("write-back failed awb=%s", conv.awb)
            status = "error"

        if status in ("done", "skipped"):
            tone = brands.brand(st["brand"]).tone
            st["stage"] = "done"
            conv.status = "resolved"
            conv.outcome = {"action": action.value, **payload}
            if p["kind"] == "reschedule":
                d = responder.fmt_date(date.fromisoformat(p["date"]), L)
                return [
                    responder.render(
                        "done_reschedule", L, tone=tone, date=d, slot=responder.slot_label(p["slot"], L)
                    )
                ]
            if p["kind"] == "address":
                return [responder.render("done_address", L, tone=tone)]
            if p["kind"] == "prepaid":
                return [responder.render("done_prepaid", L, tone=tone)]
            return [responder.render("done_rto", L, tone=tone, brand=st["brand"])]
        st["stage"] = "done"
        conv.status = "needs_human"
        append(s, type="handoff_requested", reason=f"writeback_{status}", **ctx)
        return [responder.render("write_pending", L)]

    async def _await_write(self, row_id: int) -> str:
        """Bounded wait for the write-back. On timeout the write keeps running (shielded), never cancelled
        mid-flight; the reminder loop's process_pending() also resumes anything left open."""
        task = asyncio.ensure_future(self.outbox.process(row_id))
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)
        return await asyncio.wait_for(asyncio.shield(task), get_settings().writeback_wait_s)

    # --- STOP ------------------------------------------------------------------------------------------
    async def _opt_out(self, s: AsyncSession, conv: Conversation, st: dict[str, Any]) -> list[str]:
        ctx, phash = self._ctx(conv), st["phone_hash"]
        q = select(OptOut.id).where(OptOut.tenant_fp == conv.tenant_fp, OptOut.phone_hash == phash)
        if await s.scalar(q) is None:
            s.add(OptOut(tenant_fp=conv.tenant_fp, phone_hash=phash, conversation_id=conv.id))
        conv.status = "closed_opt_out"
        conv.state = copy.deepcopy(st)
        append(s, type="opt_out", **ctx)
        out = self._send(s, conv, [responder.render("stop_ack", conv.language or "en")])

        if get_settings().opt_out_scope == "shipment":
            awbs = [conv.awb]
        else:
            same_phone = select(Shipment.awb).where(
                Shipment.tenant_fp == conv.tenant_fp, Shipment.phone_hash == phash
            )
            awbs = list(await s.scalars(same_phone))
        others = await s.scalars(
            select(Conversation).where(
                Conversation.tenant_fp == conv.tenant_fp,
                Conversation.awb.in_(awbs),
                Conversation.id != conv.id,
                Conversation.status.not_in(CLOSED),
            )
        )
        for other in others:
            other.status = "closed_opt_out"
            append(s, type="opt_out", via=conv.id, **self._ctx(other))
        await s.commit()

        for awb in awbs:  # the TMS opt-out is per shipment (UNVERIFIED); never a delivery outcome
            row = await self.outbox.enqueue(conv.tenant_fp, awb, "opt-out", Action.OPT_OUT, {}, conv.id)
            try:
                await self._await_write(row.id)
            except Exception:  # noqa: BLE001 -- the local opt-out already blocks messaging
                log.exception("opt-out write-back failed awb=%s", awb)
        return out

    # --- ops desk --------------------------------------------------------------------------------------
    async def set_takeover(self, conversation_id: str, on: bool, actor: str = "ops") -> Conversation:
        """Takeover silences the agent at once (handle() checks the flag under the same lock)."""
        async with self._locks.setdefault(conversation_id, asyncio.Lock()), self.sessions() as s:
            conv = await s.get(Conversation, conversation_id)
            if conv is None:
                raise KeyError(conversation_id)
            if conv.taken_over != on:
                conv.taken_over = on
                append(s, type="takeover_started" if on else "takeover_ended", actor=actor, **self._ctx(conv))
                await s.commit()
            return conv

    async def send_ops(self, conversation_id: str, text: str, actor: str = "ops") -> str:
        """An ops message goes out on the customer channel. Implies takeover. Raises PermissionError after
        STOP (never message an opted-out customer) and ValueError when the promise guard blocks it."""
        async with self._locks.setdefault(conversation_id, asyncio.Lock()), self.sessions() as s:
            conv = await s.get(Conversation, conversation_id)
            if conv is None:
                raise KeyError(conversation_id)
            if conv.status == "closed_opt_out":
                raise PermissionError("customer opted out")
            _, blocked = guards.check_outgoing(text, conv.language or "en")
            if blocked:
                append(s, type="promise_blocked", actor=actor, **self._ctx(conv))
                await s.commit()
                raise ValueError("promise_blocked")
            if not conv.taken_over:
                conv.taken_over = True
                append(s, type="takeover_started", actor=actor, **self._ctx(conv))
            s.add(Message(conversation_id=conv.id, direction="out", sender="ops", text=text))
            append(s, type="message_out", sender="ops", chars=len(text), **self._ctx(conv))
            await s.commit()
            return text

    # --- helpers ---------------------------------------------------------------------------------------
    def _send(self, s: AsyncSession, conv: Conversation, texts: list[str]) -> list[str]:
        out = []
        for raw in texts:
            text, blocked = guards.check_outgoing(raw, conv.language or "en")
            if blocked:
                append(s, type="promise_blocked", **self._ctx(conv))
            s.add(Message(conversation_id=conv.id, direction="out", sender="agent", text=text))
            append(s, type="message_out", chars=len(text), **self._ctx(conv))
            out.append(text)
        return out

    @staticmethod
    def _ctx(conv: Conversation) -> dict[str, Any]:
        return {"tenant_fp": conv.tenant_fp, "awb": conv.awb, "conversation_id": conv.id}


_default: Orchestrator | None = None


def get_orchestrator() -> Orchestrator:
    global _default
    if _default is None:
        _default = Orchestrator(llm=get_llm())
    return _default
