import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.config import settings
from backend.database import get_db
from backend.middleware.auth import verify_webhook_secret
from backend.models.lead import MessageDirection
from backend.schemas.api import GcalWebhookPayload, WhatsAppIngest, WhatsAppLogResponse
from backend.schemas.lead import IngestEnvelope, LeadResponse
from backend.schemas.tymeslot import TymeslotWebhookPayload
from backend.services import gcal_service, lead_service, tymeslot_service, whatsapp_service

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

    try:
        msg = await whatsapp_service.log_message(
            db,
            student_id=body.student_id,
            direction=direction,
            body=body.body,
            sent_at=body.sent_at,
            contact_phone=body.contact_phone,
            whatsapp_message_id=body.whatsapp_message_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    return WhatsAppLogResponse(status="logged", message_id=msg.id)


@router.post("/tymeslot")
async def tymeslot_webhook(
    payload: TymeslotWebhookPayload,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    if settings.tymeslot_webhook_secret:
        import secrets as _secrets
        token = request.headers.get("x-tymeslot-token", "")
        if not _secrets.compare_digest(token, settings.tymeslot_webhook_secret):
            raise HTTPException(status_code=401, detail="Invalid Tymeslot webhook secret")

    logger.info("tymeslot webhook received: event=%s body=%s", payload.event, payload.model_dump())

    handlers = {
        "booking.created": tymeslot_service.handle_booking_created,
        "booking.cancelled": tymeslot_service.handle_booking_cancelled,
        "booking.canceled": tymeslot_service.handle_booking_cancelled,
        "booking.rescheduled": tymeslot_service.handle_booking_rescheduled,
        # Student booking approval flow
        "meeting.requested": tymeslot_service.handle_meeting_requested,
        # Dashboard-created single meetings
        "meeting.created": tymeslot_service.handle_meeting_created,
        "meeting.cancelled": tymeslot_service.handle_booking_cancelled,
        "meeting.canceled": tymeslot_service.handle_booking_cancelled,
        "meeting.rescheduled": tymeslot_service.handle_booking_rescheduled,
        # Dashboard-created recurring series
        "meeting.series_requested": tymeslot_service.handle_series_requested,
        "meeting.series_created": tymeslot_service.handle_series_created,
        "meeting.series_cancelled": tymeslot_service.handle_series_cancelled,
        "meeting.series_canceled": tymeslot_service.handle_series_cancelled,
    }

    handler = handlers.get(payload.event)
    if handler is None:
        logger.info("tymeslot: unhandled event type=%s", payload.event)
        return {"status": "ignored", "event": payload.event}

    try:
        await handler(db, payload)
        await db.commit()
    except Exception:
        logger.exception("tymeslot: error handling event=%s", payload.event)
        await db.rollback()
        raise HTTPException(status_code=500, detail="Internal error")

    return {"status": "ok"}


@router.post("/gcal")
async def gcal_webhook(
    payload: GcalWebhookPayload,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    if settings.gcal_webhook_secret:
        import secrets as _secrets
        token = request.headers.get("x-gcal-secret", "")
        if not _secrets.compare_digest(token, settings.gcal_webhook_secret):
            raise HTTPException(status_code=401, detail="Invalid GCal webhook secret")

    logger.info("gcal webhook received: event_type=%s event_id=%s phone=%s", payload.event_type, payload.gcal_event_id, payload.phone)

    try:
        await gcal_service.handle_gcal_event(db, payload)
        await db.commit()
    except Exception:
        logger.exception("gcal: error handling event_id=%s", payload.gcal_event_id)
        await db.rollback()
        raise HTTPException(status_code=500, detail="Internal error")

    return {"status": "ok"}
