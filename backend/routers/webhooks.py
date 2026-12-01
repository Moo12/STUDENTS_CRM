import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.middleware.auth import verify_webhook_secret
from backend.models.lead import MessageDirection, Student
from backend.schemas.api import WhatsAppIngest, WhatsAppLogResponse
from backend.schemas.lead import IngestEnvelope, LeadResponse
from backend.services import lead_service, whatsapp_service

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


@router.post("/whatsapp", response_model=WhatsAppLogResponse)
async def log_whatsapp_message(
    body: WhatsAppIngest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    try:
        verify_webhook_secret(request)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")

    try:
        direction = MessageDirection(body.direction)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid direction: {body.direction}")

    from sqlalchemy import select
    result = await db.execute(select(Student).where(Student.id == body.student_id))
    student = result.scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=422, detail="student_id not found")

    msg = await whatsapp_service.log_message(
        db,
        student_id=body.student_id,
        parent_id=student.parent_id,
        direction=direction,
        body=body.body,
        sent_at=body.sent_at,
        whatsapp_message_id=body.whatsapp_message_id,
    )
    return WhatsAppLogResponse(status="logged", message_id=msg.id)
