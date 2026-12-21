"""Smoke test the TMS client + outbox: list NDR events across pages, reschedule one shipment twice.

  uv run python scripts/smoke_tms.py            # real sandbox: TMS_API_KEY from .env, or creates a tenant
  uv run python scripts/smoke_tms.py --fake     # in-process FakeTMS (with a lost response injected)

Uses a throwaway SQLite DB. Stays well under the 30 req/min limit (about 10 calls).
"""

import argparse
import asyncio
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/smoke.db"

from app.config import get_settings  # noqa: E402
from app.db.models import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.tms.client import TMSClient, create_tenant  # noqa: E402
from app.tms.models import Action  # noqa: E402
from app.writeback.outbox import Outbox  # noqa: E402


async def main(use_fake: bool, max_pages: int) -> None:
    transport = None
    if use_fake:
        from tests.fake_tms import FakeTMS

        fake = FakeTMS()
        transport = fake.transport()
        base_url = "http://fake-tms"
        api_key = await create_tenant(base_url, transport=transport)
    else:
        base_url = get_settings().tms_base_url
        api_key = get_settings().tms_api_key or await create_tenant(base_url)
    client = TMSClient(api_key, base_url=base_url, transport=transport, page_cap=max_pages)
    print(f"tenant {client.fp} @ {base_url}")

    events = []
    async for page, evs in client.iter_ndr_pages():
        print(f"  page {page}: {len(evs)} events")
        events += evs
    print(f"listed {len(events)} NDR events, {len({e.awb for e in events})} unique AWBs")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    ob = Outbox(SessionLocal, lambda fp: client)
    ev = events[0]
    d = date.today() + timedelta(days=1)
    payload = {"date": (d + timedelta(days=1 if d.weekday() == 6 else 0)).isoformat(), "slot": "morning"}
    if use_fake:
        fake.inject("lost_timeout", on="write")
        print("injected: first write succeeds but its response is lost")

    row = await ob.enqueue(client.fp, ev.awb, ev.ndr_id, Action.RESCHEDULE, payload)
    print(f"1st reschedule {ev.awb} -> {payload}: {await ob.process(row.id)}")

    dup = await ob.enqueue(client.fp, ev.awb, ev.ndr_id, Action.RESCHEDULE, payload)
    print(
        f"2nd reschedule, same episode: same outbox row={dup.id == row.id}, status={await ob.process(dup.id)}"
    )

    again = await ob.enqueue(client.fp, ev.awb, ev.ndr_id + "-replay", Action.RESCHEDULE, payload)
    print(
        f"2nd reschedule, fresh outbox row: {await ob.process(again.id)} (read-before-write saw it applied)"
    )

    state = await client.get_shipment(ev.awb)
    print(f"TMS state now: reattempt={state.reattempt}")
    if use_fake:
        print(f"TMS reschedule changes for {ev.awb}: {len(fake.changes(ev.awb))}  (must be 1)")
    await client.aclose()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--fake", action="store_true")
    p.add_argument("--max-pages", type=int, default=3)
    a = p.parse_args()
    asyncio.run(main(a.fake, a.max_pages))
