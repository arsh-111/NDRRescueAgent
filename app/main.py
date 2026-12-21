import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agent.guards import install_log_masking
from app.config import get_settings
from app.eval_hooks.routes import router as eval_router
from app.tms.fake_routes import router as fake_tms_router

logging.basicConfig(level=get_settings().log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
install_log_masking()

app = FastAPI(title="Dellivery NDR Rescue Agent")
app.include_router(eval_router)
app.include_router(fake_tms_router)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


# Serve the built React app (web/dist) when present, with SPA fallback for /chat/* and /console.
WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
if WEB_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        return FileResponse(WEB_DIST / "index.html")
