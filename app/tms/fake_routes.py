"""HTTP face of the in-process FakeTMS (FAKE_TMS_ENABLED only), so remote tests can drive a deployment.

/fake-tms/<TMS path>            same API as app/tms/schema.py describes (sk_fake_ keys only)
/fake-tms/_debug/tenants        POST {"events": [...]} -> {"api_key": "sk_fake_..."}
/fake-tms/_debug/writes         GET ?api_key=... -> every change applied for that tenant
"""

from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from app.config import get_settings
from app.tms.fake import make_events, shared_fake


def require_fake() -> None:
    if not get_settings().fake_tms_enabled:
        raise HTTPException(status_code=404)


router = APIRouter(prefix="/fake-tms", dependencies=[Depends(require_fake)], include_in_schema=False)


class TenantRequest(BaseModel):
    events: list[dict[str, Any]] | None = None


@router.post("/_debug/tenants")
async def create_tenant(req: TenantRequest) -> dict[str, str]:
    return {"api_key": shared_fake().create_tenant(req.events or make_events(20, prefix="DEMO", mixed=True))}


@router.get("/_debug/writes")
async def writes(api_key: str) -> list[dict[str, Any]]:
    return [
        {"awb": awb, "action": action.value, "body": body}
        for key, awb, action, body in shared_fake().writes
        if key == api_key
    ]


@router.api_route("/{path:path}", methods=["GET", "POST"])
async def proxy(path: str, request: Request) -> Response:
    req = httpx.Request(
        request.method,
        f"http://fake-tms/{path}?{request.url.query}",
        headers=dict(request.headers),
        content=await request.body(),
    )
    resp = shared_fake().handle(req)
    return Response(resp.content, status_code=resp.status_code, media_type="application/json")
