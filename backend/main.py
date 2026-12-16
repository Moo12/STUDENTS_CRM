import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from backend.middleware.auth import SessionAuthMiddleware
from backend.routers import api, ui, webhooks

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def _auto_transition_loop() -> None:
    from backend.database import AsyncSessionLocal
    from backend.services.lesson_service import auto_transition_to_pending

    # Run once immediately on startup, then every hour
    while True:
        try:
            async with AsyncSessionLocal() as db:
                count = await auto_transition_to_pending(db)
                await db.commit()
                if count:
                    logger.info("auto-transition: %d lessons → pending_approval", count)
        except Exception:
            logger.exception("auto-transition: unexpected error")
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(_auto_transition_loop())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


app = FastAPI(title="Tutoring CRM", docs_url=None, redoc_url=None, lifespan=lifespan)

app.add_middleware(SessionAuthMiddleware)

app.include_router(api.router)
app.include_router(webhooks.router)
app.include_router(ui.router)


@app.get("/health")
async def health():
    return {"status": "ok"}
