import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.middleware.auth import verify_webhook_secret
from backend.schemas.lead import IngestEnvelope, LeadResponse
from backend.services import lead_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


@router.post("/ingest", response_model=LeadResponse)
async def ingest_lead(
    envelope: IngestEnvelope,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    try:
        verify_webhook_secret(request)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")

    if envelope.event != "new_lead":
        raise HTTPException(status_code=422, detail=f"Unsupported event: {envelope.event}")

    try:
        result = await lead_service.upsert_lead(db, envelope.source, envelope.payload)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception:
        logger.exception("Unexpected error during lead ingest")
        raise HTTPException(status_code=500, detail="Internal error")

    return result
