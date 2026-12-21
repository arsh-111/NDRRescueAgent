"""Our own persistence.

Tenant isolation: every row carries `tenant_fp` (truncated sha256 of the TMS api key).
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, datetime: DateTime(timezone=True)}


class Shipment(Base):
    __tablename__ = "shipments"
    __table_args__ = (UniqueConstraint("tenant_fp", "awb"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_fp: Mapped[str] = mapped_column(String(32), index=True)
    awb: Mapped[str] = mapped_column(String(64))
    brand: Mapped[str | None] = mapped_column(String(128))
    city: Mapped[str | None] = mapped_column(String(64))
    pincode: Mapped[str | None] = mapped_column(String(6))
    payment_mode: Mapped[str | None] = mapped_column(String(16))
    cod_amount: Mapped[int | None]
    phone_hash: Mapped[str | None] = mapped_column(String(32), index=True)  # opt-out lookups, never the phone
    raw: Mapped[dict[str, Any]] = mapped_column(default=dict)  # last TMS payload (contains PII: never log)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class NdrEvent(Base):
    __tablename__ = "ndr_events"
    __table_args__ = (UniqueConstraint("tenant_fp", "ndr_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_fp: Mapped[str] = mapped_column(String(32), index=True)
    ndr_id: Mapped[str] = mapped_column(String(64))  # TMS event id, or awb|attempt|reason if absent
    awb: Mapped[str] = mapped_column(String(64), index=True)
    reason_code: Mapped[str] = mapped_column(String(64))
    courier_remark: Mapped[str | None] = mapped_column(Text)
    attempt_no: Mapped[int | None]
    attempted_at: Mapped[datetime | None]
    raw: Mapped[dict[str, Any]] = mapped_column(default=dict)
    received_at: Mapped[datetime] = mapped_column(default=utcnow)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_fp: Mapped[str] = mapped_column(String(32), index=True)
    awb: Mapped[str] = mapped_column(String(64), index=True)
    ndr_event_id: Mapped[int | None] = mapped_column(ForeignKey("ndr_events.id"))
    status: Mapped[str] = mapped_column(String(32), default="open", index=True)
    language: Mapped[str | None] = mapped_column(String(16))
    state: Mapped[dict[str, Any]] = mapped_column(default=dict)  # state machine slots
    outcome: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    taken_over: Mapped[bool] = mapped_column(default=False)
    reminder_sent_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    direction: Mapped[str] = mapped_column(String(8))  # in | out
    sender: Mapped[str] = mapped_column(String(16))  # customer | agent | ops
    text: Mapped[str] = mapped_column(Text)
    nlu: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # raw NLU JSON for inbound turns
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class TimelineEvent(Base):
    """Append-only. Never update or delete rows."""

    __tablename__ = "timeline_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_fp: Mapped[str] = mapped_column(String(32), index=True)
    awb: Mapped[str] = mapped_column(String(64), index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(36), index=True)
    type: Mapped[str] = mapped_column(String(48))
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class WritebackOutbox(Base):
    __tablename__ = "writeback_outbox"

    id: Mapped[int] = mapped_column(primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)
    tenant_fp: Mapped[str] = mapped_column(String(32), index=True)
    awb: Mapped[str] = mapped_column(String(64), index=True)
    episode_id: Mapped[str] = mapped_column(String(64))
    conversation_id: Mapped[str | None] = mapped_column(String(36), index=True)
    action: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # pending -> in_flight -> done | skipped | failed | blocked
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class OptOut(Base):
    """STOP is per phone number (hashed) within a tenant: blocks every shipment to that number."""

    __tablename__ = "opt_outs"
    __table_args__ = (UniqueConstraint("tenant_fp", "phone_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_fp: Mapped[str] = mapped_column(String(32), index=True)
    phone_hash: Mapped[str] = mapped_column(String(32))
    conversation_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
