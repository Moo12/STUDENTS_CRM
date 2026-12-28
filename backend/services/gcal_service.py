import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.lead import (
    Lesson,
    LessonLocation,
    LessonStatus,
    Parent,
    RecurringSchedule,
    Source,
    Student,
    StudentStatus,
)
from backend.schemas.api import GcalWebhookPayload
from backend.schemas.lead import normalize_phone_e164
from backend.services.tymeslot_service import _resolve_student

_ISRAEL_TZ = ZoneInfo("Asia/Jerusalem")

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


async def _get_or_create_recurring_schedule(
    db: AsyncSession, student_id: str, scheduled_at: datetime, duration_minutes: int
) -> RecurringSchedule:
    """Find an existing RecurringSchedule for this student+weekday+time, or create one."""
    ist = scheduled_at.astimezone(_ISRAEL_TZ)
    # Israeli weekday: Sun=0 … Sat=6  (Python: Mon=0 … Sun=6)
    weekday = (ist.weekday() + 1) % 7
    lesson_time = ist.strftime("%H:%M")

    result = await db.execute(
        select(RecurringSchedule).where(
            RecurringSchedule.student_id == student_id,
            RecurringSchedule.weekday == weekday,
            RecurringSchedule.lesson_time == lesson_time,
            RecurringSchedule.ends_on.is_(None),
        )
    )
    schedule = result.scalar_one_or_none()
    if schedule is None:
        schedule = RecurringSchedule(
            student_id=student_id,
            weekday=weekday,
            lesson_time=lesson_time,
            duration_minutes=duration_minutes,
            starts_on=ist.replace(tzinfo=None),
        )
        db.add(schedule)
        await db.flush()
        logger.info("gcal: created recurring_schedule=%s student=%s %s %s", schedule.id, student_id, weekday, lesson_time)
    return schedule


async def _find_lesson_by_gcal_id(db: AsyncSession, gcal_event_id: str) -> Lesson | None:
    result = await db.execute(
        select(Lesson).where(Lesson.tymeslot_booking_id == gcal_event_id)
    )
    return result.scalar_one_or_none()


async def _find_lesson_by_phone_and_time(
    db: AsyncSession, phone: str | None, time_str: str | None
) -> Lesson | None:
    """Fallback lookup: find a non-cancelled lesson for a student by phone near a given time."""
    if not phone or not time_str:
        return None
    phone_e164 = normalize_phone_e164(phone.strip())
    if not phone_e164:
        return None
    try:
        target = datetime.fromisoformat(time_str.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    window = timedelta(minutes=30)
    result = await db.execute(
        select(Lesson)
        .join(Student, Lesson.student_id == Student.id)
        .where(
            and_(
                Student.phone_e164 == phone_e164,
                Lesson.scheduled_at >= target - window,
                Lesson.scheduled_at <= target + window,
                Lesson.status != LessonStatus.canceled,
            )
        )
    )
    return result.scalar_one_or_none()


async def _find_student_by_email(db: AsyncSession, email: str) -> Student | None:
    """Look up an existing student by attendee email — case-insensitive."""
    email_lower = email.lower()
    result = await db.execute(
        select(Student).where(func.lower(Student.email) == email_lower)
    )
    student = result.scalar_one_or_none()
    if student:
        return student
    result = await db.execute(
        select(Student)
        .join(Parent, Student.parent_id == Parent.id)
        .where(func.lower(Parent.email) == email_lower)
    )
    return result.scalars().first()


async def _get_or_create_student_by_email(
    db: AsyncSession, email: str, name: str, source: Source, is_online: bool
) -> Student:
    """Find or create a student from an attendee email with no phone.

    Uses 'gcal:{email}' as a placeholder phone_e164 so the NOT NULL
    constraint is satisfied without a schema migration. The tutor can
    update the real phone later from the CRM.
    """
    from backend.services.tymeslot_service import _get_or_create_parent, _get_or_create_student

    placeholder_phone = f"gcal:{email}"
    parent = await _get_or_create_parent(db, name or email, placeholder_phone, email)
    student = await _get_or_create_student(db, parent, source, name or email, is_online, email=email)
    return student


async def handle_gcal_event(db: AsyncSession, payload: GcalWebhookPayload) -> None:
    if payload.event_type == "reschedule":
        await _handle_gcal_reschedule(db, payload)
    elif payload.event_type == "cancellation":
        await _handle_gcal_cancellation(db, payload)
    else:
        await _handle_gcal_booking(db, payload)


async def _handle_gcal_booking(db: AsyncSession, payload: GcalWebhookPayload) -> None:
    gcal_id = payload.gcal_event_id or ""
    # Recurring instances have IDs like baseId_YYYYMMDDTHHMMSSZ — each is unique.
    # They all share the same iCalUID (tymeslot_uid), so using it as the booking key
    # would cause every occurrence after the first to be silently dropped.
    # For single events, prefer tymeslot_uid so the GCal and Tymeslot webhooks
    # deduplicate correctly when both fire for the same student booking.
    is_recurring_instance = bool(re.search(r'_[A-Z0-9]+T\d{6}Z$', gcal_id))
    booking_key = gcal_id if is_recurring_instance else (payload.tymeslot_uid or gcal_id)

    if booking_key:
        if await _find_lesson_by_gcal_id(db, booking_key):
            logger.info("gcal: already processed booking key=%s", booking_key)
            return

    phone_e164 = normalize_phone_e164(payload.phone.strip()) if payload.phone else None

    student = None
    if phone_e164:
        is_online = payload.location == "online"
        source = await _get_or_create_gcal_source(db)
        student, _parent = await _resolve_student(
            db,
            phone_e164,
            payload.student_name or "לא ידוע",
            payload.attendee_email,
            source,
            is_online,
            is_trial=False,
        )
    elif payload.attendee_email:
        is_online = payload.location == "online"
        source = await _get_or_create_gcal_source(db)
        student = await _find_student_by_email(db, payload.attendee_email)
        if student is None:
            student = await _get_or_create_student_by_email(
                db, payload.attendee_email,
                payload.student_name or payload.attendee_email,
                source, is_online,
            )
            logger.info(
                "gcal: created email-only student=%s email=%s event_id=%s",
                student.id, payload.attendee_email, payload.gcal_event_id,
            )
        else:
            logger.info(
                "gcal: matched student=%s by email=%s event_id=%s",
                student.id, payload.attendee_email, payload.gcal_event_id,
            )
    else:
        logger.warning("gcal: no phone and no email — skipping booking event_id=%s", payload.gcal_event_id)
        return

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
                    Lesson.status != LessonStatus.canceled,
                )
            )
        )
        if dup.scalar_one_or_none():
            logger.info(
                "gcal: duplicate lesson skipped — student=%s already has lesson near %s",
                student.id, scheduled_at,
            )
            return

    schedule_id = None
    if is_recurring_instance and scheduled_at:
        schedule = await _get_or_create_recurring_schedule(
            db, student.id, scheduled_at, payload.duration or 60
        )
        schedule_id = schedule.id

    lesson = Lesson(
        student_id=student.id,
        scheduled_at=scheduled_at or datetime.now(timezone.utc),
        duration_minutes=payload.duration,
        status=LessonStatus.scheduled,
        location=LessonLocation.online if is_online else LessonLocation.student_place,
        lesson_rate=student.lesson_rate,
        tymeslot_booking_id=booking_key,
        zoom_link=payload.zoom_url,
        notes=" | ".join(filter(None, [payload.student_name, payload.zoom_url if is_online else None])) or None,
        extra={"source": "gcal", "lesson_type": payload.lesson_type},
        schedule_id=schedule_id,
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
        lesson = await _find_lesson_by_phone_and_time(db, payload.phone, payload.old_start_time)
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
    if lesson.status == LessonStatus.canceled:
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
        lesson = await _find_lesson_by_phone_and_time(db, payload.phone, payload.start_time)
    if lesson is None:
        logger.warning("gcal: cancellation — no lesson found for event_id=%s", payload.gcal_event_id)
        return

    lesson.status = LessonStatus.canceled
    await db.flush()
    logger.info(
        "gcal: cancellation lesson=%s event_id=%s",
        lesson.id, payload.gcal_event_id,
    )
