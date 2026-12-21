"""Append-only per-shipment event log. Never update or delete; the caller commits."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import TimelineEvent


def append(
    session: AsyncSession,
    *,
    tenant_fp: str,
    awb: str,
    type: str,
    conversation_id: str | None = None,
    **data: Any,
) -> None:
    session.add(
        TimelineEvent(tenant_fp=tenant_fp, awb=awb, conversation_id=conversation_id, type=type, data=data)
    )


def iso(dt: datetime) -> str:
    """ISO 8601 with an explicit UTC offset. SQLite hands back naive datetimes (stored as UTC); without the
    offset browsers read them as local time."""
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()
