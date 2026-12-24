import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, select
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


async def _find_lesson_by_gcal_id(db: AsyncSession, gcal_event_id: str) -> Lesson | None:
    result = await db.execute(
        select(Lesson).where(Lesson.tymeslot_booking_id == gcal_event_id)
    )
    return result.scalar_one_or_none()


async def handle_gcal_event(db: AsyncSession, payload: GcalWebhookPayload) -> None:
    if payload.event_type == "reschedule":
        await _handle_gcal_reschedule(db, payload)
    elif payload.event_type == "cancellation":
        await _handle_gcal_cancellation(db, payload)
    else:
        await _handle_gcal_booking(db, payload)


async def _handle_gcal_booking(db: AsyncSession, payload: GcalWebhookPayload) -> None:
    if payload.gcal_event_id:
        if await _find_lesson_by_gcal_id(db, payload.gcal_event_id):
            logger.info("gcal: already processed booking event_id=%s", payload.gcal_event_id)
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
        is_trial=False,
    )

    if student.status not in (StudentStatus.active, StudentStatus.after_trial_lesson):
        student.status = StudentStatus.active

    scheduled_at = None
    try:
        scheduled_at = datetime.fromisoformat(payload.start_time.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        logger.warning("gcal: could not parse start_time=%s", payload.start_time)

    # Dedup against any other source (e.g. Tymeslot webhook) that may have
    # already created a lesson for the same student within a 30-minute window.
    if scheduled_at:
        window = timedelta(minutes=30)
        dup = await db.execute(
            select(Lesson).where(
                and_(
                    Lesson.student_id == student.id,
                    Lesson.scheduled_at >= scheduled_at - window,
                    Lesson.scheduled_at <= scheduled_at + window,
                    Lesson.status != LessonStatus.cancelled,
                )
            )
        )
        if dup.scalar_one_or_none():
            logger.info(
                "gcal: duplicate lesson skipped — student=%s already has lesson near %s",
                student.id, scheduled_at,
            )
            return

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
        "gcal: booking lesson=%s student=%s event_id=%s",
        lesson.id, student.id, payload.gcal_event_id,
    )


async def _handle_gcal_reschedule(db: AsyncSession, payload: GcalWebhookPayload) -> None:
    if not payload.gcal_event_id:
        logger.warning("gcal: reschedule missing gcal_event_id")
        return

    lesson = await _find_lesson_by_gcal_id(db, payload.gcal_event_id)
    if lesson is None:
        logger.warning("gcal: reschedule — no lesson found for event_id=%s", payload.gcal_event_id)
        return

    if not payload.start_time:
        logger.warning("gcal: reschedule missing start_time for event_id=%s", payload.gcal_event_id)
        return

    try:
        new_scheduled_at = datetime.fromisoformat(payload.start_time.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        logger.warning("gcal: reschedule could not parse start_time=%s", payload.start_time)
        return

    lesson.scheduled_at = new_scheduled_at
    lesson.duration_minutes = payload.duration
    if lesson.status == LessonStatus.cancelled:
        lesson.status = LessonStatus.scheduled

    await db.flush()
    logger.info(
        "gcal: reschedule lesson=%s event_id=%s new_time=%s",
        lesson.id, payload.gcal_event_id, new_scheduled_at,
    )


async def _handle_gcal_cancellation(db: AsyncSession, payload: GcalWebhookPayload) -> None:
    if not payload.gcal_event_id:
        logger.warning("gcal: cancellation missing gcal_event_id")
        return

    lesson = await _find_lesson_by_gcal_id(db, payload.gcal_event_id)
    if lesson is None:
        logger.warning("gcal: cancellation — no lesson found for event_id=%s", payload.gcal_event_id)
        return

    lesson.status = LessonStatus.cancelled
    await db.flush()
    logger.info(
        "gcal: cancellation lesson=%s event_id=%s",
        lesson.id, payload.gcal_event_id,
    )
