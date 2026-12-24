import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.lead import (
    Lesson,
    LessonLocation,
    LessonStatus,
    Source,
    StudentStatus,
)
from backend.schemas.api import GcalWebhookPayload
from backend.schemas.lead import normalize_phone_e164
from backend.services.tymeslot_service import _resolve_student

logger = logging.getLogger(__name__)


async def _get_or_create_gcal_source(db: AsyncSession) -> Source:
    result = await db.execute(select(Source).where(Source.slug == "gcal"))
    source = result.scalar_one_or_none()
    if source is None:
        source = Source(
            id=str(uuid.uuid4()),
            slug="gcal",
            name="Dashboard (מעיין)",
        )
        db.add(source)
        await db.flush()
    return source


async def handle_gcal_event(db: AsyncSession, payload: GcalWebhookPayload) -> None:
    """Handle a tutor-created Google Calendar lesson synced to CRM."""

    # Idempotency — reuse tymeslot_booking_id column as a generic external event ID
    if payload.gcal_event_id:
        existing = await db.execute(
            select(Lesson).where(Lesson.tymeslot_booking_id == payload.gcal_event_id)
        )
        if existing.scalar_one_or_none():
            logger.info("gcal: already processed event_id=%s", payload.gcal_event_id)
            return

    phone_e164 = normalize_phone_e164(payload.phone.strip()) if payload.phone else None
    if not phone_e164:
        logger.warning("gcal: could not normalize phone=%s", payload.phone)
        return

    is_online = payload.location == "online"
    source = await _get_or_create_gcal_source(db)
    student, _parent = await _resolve_student(
        db,
        phone_e164,
        payload.student_name or "לא ידוע",
        None,
        source,
        is_online,
        is_trial=False,  # tutor-created meetings are never trials
    )

    # Only bump status forward — never downgrade an active student
    if student.status not in (StudentStatus.active, StudentStatus.after_trial_lesson):
        student.status = StudentStatus.active

    scheduled_at = None
    try:
        scheduled_at = datetime.fromisoformat(payload.start_time.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        logger.warning("gcal: could not parse start_time=%s", payload.start_time)

    lesson = Lesson(
        student_id=student.id,
        scheduled_at=scheduled_at or datetime.now(timezone.utc),
        duration_minutes=payload.duration,
        status=LessonStatus.scheduled,
        location=LessonLocation.online if is_online else LessonLocation.student_place,
        lesson_rate=student.lesson_rate,
        tymeslot_booking_id=payload.gcal_event_id,
        zoom_link=payload.zoom_url,
        extra={"source": "gcal", "lesson_type": payload.lesson_type},
    )
    db.add(lesson)
    await db.flush()
    logger.info(
        "gcal: lesson=%s student=%s event_id=%s",
        lesson.id, student.id, payload.gcal_event_id,
    )
