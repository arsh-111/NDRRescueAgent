import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agent.guards import install_log_masking
from app.agent.orchestrator import get_orchestrator
from app.config import get_settings
from app.console import chat as console_chat
from app.console import routes as console_routes
from app.eval_hooks.routes import router as eval_router
from app.tms import poller
from app.tms.fake_routes import router as fake_tms_router
from app.voice.routes import router as voice_router

logging.basicConfig(level=get_settings().log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
install_log_masking()

log = logging.getLogger("app")


async def reminders_forever() -> None:
    while True:
        try:
            orch = get_orchestrator()
            counts = await orch.tick()
            await orch.outbox.process_pending()  # resume write-backs left open (restart, timeout)
            if any(counts.values()):
                log.info("reminder tick %s", counts)
        except Exception:  # noqa: BLE001 (keep the scheduler alive)
            log.exception("scheduler tick crashed")
        await asyncio.sleep(get_settings().reminder_check_s)


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    tasks = [asyncio.create_task(reminders_forever())]
    if s.tms_api_key:
        if s.poller_enabled:
            tasks.append(asyncio.create_task(poller.poll_forever()))
        if poller.public_url():
            tasks.append(asyncio.create_task(poller.register_webhook()))
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="Dellivery NDR Rescue Agent", lifespan=lifespan)
app.include_router(eval_router)
app.include_router(fake_tms_router)
app.include_router(poller.router)
app.include_router(console_routes.router)
app.include_router(console_chat.router)
app.include_router(voice_router)


@app.get("/healthz")
async def healthz() -> dict[str, object]:
    s = get_settings()
    keys = {"groq": s.groq_api_key, "openrouter": s.openrouter_api_key, "gemini": s.gemini_api_key}
    # Provider names with a key set, in chain order (never the keys); [] = rules-only NLU.
    llm = [n.strip() for n in s.llm_chain.split(",") if keys.get(n.strip())]
    return {"status": "ok", "llm": llm}


# Serve the built React app (web/dist) when present, with SPA fallback for /chat/* and /console.
WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
if WEB_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        return FileResponse(WEB_DIST / "index.html")
