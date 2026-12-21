"""NDR ingestion for OUR tenant (TMS_API_KEY). Polling is primary; the TMS webhook is a second trigger.

The feed lists OPEN NDRs only and closed ones drop out, so page offsets shift: a stored page checkpoint
would skip events. New NDRs are appended at the end, so each poll walks BACKWARDS from the last page and
stops at the first page with nothing new. Dedupe is on ndr_id (Orchestrator.ingest), shared with the
webhook and the eval hooks.
"""

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from app.agent.orchestrator import Orchestrator, get_orchestrator
from app.config import get_settings
from app.tms.client import TMSClient, TMSError, client_for, register_key

log = logging.getLogger("app.tms.poller")
router = APIRouter()
WEBHOOK_PATH = "/api/webhooks/tms/{tenant_fp}"


async def poll_once(orch: Orchestrator, client: TMSClient) -> int:
    first, last = await client.ndr_page(1)
    started = 0
    for page in range(min(last, client.page_cap), 1, -1):
        events, _ = await client.ndr_page(page)
        new = [cid for e in events if (cid := await orch.ingest(client.fp, e))]
        started += len(new)
        if not new:
            return started  # older pages were seen on a previous poll
    started += len([cid for e in first if (cid := await orch.ingest(client.fp, e))])
    return started


async def poll_forever() -> None:
    s = get_settings()
    fp = register_key(s.tms_api_key)
    while True:
        try:
            n = await poll_once(get_orchestrator(), client_for(fp))
            log.info("poll done tenant=%s new_conversations=%d", fp, n)
        except TMSError as e:
            log.warning("poll failed tenant=%s: %s", fp, e)
        except Exception:  # noqa: BLE001 (keep the poller alive)
            log.exception("poll crashed tenant=%s", fp)
        await asyncio.sleep(s.poll_interval_s)


def public_url() -> str:
    s = get_settings()
    return (s.public_base_url or s.render_external_url).rstrip("/")


async def register_webhook() -> None:
    """Best effort at startup; polling covers us if this fails (the webhook is lossy anyway)."""
    s = get_settings()
    fp = register_key(s.tms_api_key)
    url = public_url() + WEBHOOK_PATH.format(tenant_fp=fp)
    try:
        await client_for(fp).register_webhook(url)
        log.info("webhook registered tenant=%s path=%s", fp, WEBHOOK_PATH)
    except TMSError as e:
        log.warning("webhook registration failed tenant=%s: %s", fp, e)


def _awb(body: Any) -> str | None:
    # Payload shape of ndr.created is unobserved (docs/tms-api.md): accept the AWB at the top level or nested.
    if not isinstance(body, dict):
        return None
    for node in (body, body.get("data"), body.get("ndr"), (body.get("data") or {}).get("ndr")):
        if isinstance(node, dict) and isinstance(node.get("awb"), str):
            return node["awb"]
    return None


async def _ingest_awb(tenant_fp: str, awb: str) -> None:
    try:
        ndr = await client_for(tenant_fp).find_ndr(awb)  # never trust the payload: re-read with our key
        if ndr:
            await get_orchestrator().ingest(tenant_fp, ndr)
    except Exception:  # noqa: BLE001 (the poller will pick it up)
        log.exception("webhook ingest failed tenant=%s awb=%s", tenant_fp, awb)


@router.post(WEBHOOK_PATH, status_code=202)
async def tms_webhook(tenant_fp: str, request: Request, tasks: BackgroundTasks) -> dict[str, str]:
    # shortcut: the path's tenant fingerprint is not a secret; a forged call only costs one read with our key.
    try:
        client_for(tenant_fp)
    except KeyError:
        raise HTTPException(404) from None
    try:
        body = await request.json()
    except ValueError:
        body = None
    awb = _awb(body)
    if awb is None:
        log.warning("webhook without an awb tenant=%s", tenant_fp)
        return {"status": "ignored"}
    tasks.add_task(_ingest_awb, tenant_fp, awb)
    return {"status": "accepted"}
