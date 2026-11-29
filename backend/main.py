import logging

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.middleware.auth import SessionAuthMiddleware
from backend.routers import ui, webhooks

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Tutoring CRM", docs_url=None, redoc_url=None)

app.add_middleware(SessionAuthMiddleware)

app.include_router(webhooks.router)
app.include_router(ui.router)


@app.get("/health")
async def health():
    return {"status": "ok"}
