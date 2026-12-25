import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.lead import (
    CancelInitiator,
    Lesson,
    LessonLocation,
    LessonStatus,
    NotificationSettings,
    Parent,
    RecurringSchedule,
    Source,
    Student,
    StudentStatus,
)
from backend.schemas.lead import normalize_phone_e164
from backend.schemas.tymeslot import (
    TymeslotAttendee,
    TymeslotBooking,
    TymeslotCustomFieldAnswer,
    TymeslotMeetingType,
    TymeslotWebhookPayload,
)

logger = logging.getLogger(__name__)

TRIAL_SLUGS = {"one-time-class", "single-online"}
ONLINE_SLUGS = {"online", "single-online"}

# Dashboard-created meetings are only processed when the title starts with this prefix.
# Convention: title must begin with "שיעור" (e.g. "שיעור מתמטיקה - דן").
DASHBOARD_MEETING_TITLE_PREFIX = "שיעור"

# Matches Israeli mobile numbers written anywhere in a text field, with optional label.
# Accepts: 0522574817 / +972522574817 / tel: 052-257-4817 etc.
_PHONE_RE = re.compile(
    r'(?:(?:tel|phone|טלפון)[:\s-]*)?((?:\+?972|0)[5]\d[\s-]?\d{3}[\s-]?\d{4})'
)

DEFAULT_CONFIRMATION_TEMPLATE = (
    "שלום {student_name}! שיעורך נקבע ל-{lesson_date} בשעה {lesson_time}."
    "{zoom_line}"
    " נתראה! 🎓"
)
DEFAULT_REMINDER_TEMPLATE = (
    "תזכורת: שיעורך עם מעיין מתחיל בעוד {minutes} דקות."
    "{zoom_line}"
)
DEFAULT_POST_TRIAL_TEMPLATE = (
    "שלום {student_name}! תודה על השיעור הניסיון. מקווה שנהנת! "
    "אשמח לשמוע אם תרצה להמשיך עם שיעורים קבועים. 😊"
)


async def _get_or_create_tymeslot_source(db: AsyncSession) -> Source:
    result = await db.execute(select(Source).where(Source.slug == "tymeslot"))
    source = result.scalar_one_or_none()
    if source is None:
        source = Source(
            id=str(uuid.uuid4()),
            slug="tymeslot",
            name="Tymeslot Self-Booking",
        )
        db.add(source)
        await db.flush()
    return source


async def _get_or_create_parent(
    db: AsyncSession, name: str, phone_e164: str, email: Optional[str]
) -> Parent:
    result = await db.execute(select(Parent).where(Parent.phone_e164 == phone_e164))
    parent = result.scalar_one_or_none()
    if parent is None:
        parent = Parent(name=name, phone_e164=phone_e164, email=email)
        db.add(parent)
        await db.flush()
    else:
        if email and not parent.email:
            parent.email = email
    return parent


async def _get_or_create_student(
    db: AsyncSession, parent: Parent, source: Source, name: str, is_online: bool,
    email: Optional[str] = None,
) -> Student:
    result = await db.execute(
        select(Student).where(
            Student.parent_id == parent.id,
            Student.name == name,
            Student.source_id == source.id,
        )
    )
    student = result.scalar_one_or_none()
    if student is None:
        from backend.models.lead import LessonType
        student = Student(
            parent_id=parent.id,
            source_id=source.id,
            name=name,
            grade="unknown",
            lesson_type=LessonType.online if is_online else LessonType.in_person,
            status=StudentStatus.trial_lesson,
            email=email,
            custom_metadata={},
        )
        db.add(student)
        await db.flush()
    else:
        if email and not student.email:
            student.email = email
    return student


async def _resolve_student(
    db: AsyncSession,
    phone_e164: str,
    attendee_name: str,
    attendee_email: Optional[str],
    source: Source,
    is_online: bool,
    is_trial: bool,
) -> tuple[Student, Parent]:
    """
    Find or create a student+parent pair from a phone number, trying every
    storage location in priority order:

      1. Student.phone_e164 (phone stored directly on the student row)
      2. Parent.phone_e164  (phone stored on the parent row)
         → then pick the best-matching student under that parent
      3. Create new parent + student if nothing matched
    """
    # 1. Direct student phone match
    s_result = await db.execute(select(Student).where(Student.phone_e164 == phone_e164))
    students_by_phone = s_result.scalars().all()
    if students_by_phone:
        name_lower = attendee_name.strip().lower()
        # Prefer exact name match, else single result, else first
        student = (
            next((s for s in students_by_phone if s.name.lower() == name_lower), None)
            or (students_by_phone[0] if len(students_by_phone) == 1 else None)
            or students_by_phone[0]
        )
        parent_result = await db.execute(select(Parent).where(Parent.id == student.parent_id))
        parent = parent_result.scalar_one()
        logger.info("tymeslot: matched student=%s via student.phone_e164=%s", student.id, phone_e164)
        return student, parent

    # 2. Parent phone match
    parent = await _get_or_create_parent(db, attendee_name or "Unknown", phone_e164, attendee_email)
    name_lower = attendee_name.strip().lower()

    tymeslot_result = await db.execute(
        select(Student).where(Student.parent_id == parent.id, Student.source_id == source.id)
    )
    student = tymeslot_result.scalar_one_or_none()

    if student is None:
        all_result = await db.execute(select(Student).where(Student.parent_id == parent.id))
        existing = all_result.scalars().all()
        if existing:
            student = (
                next((s for s in existing if s.name.lower() == name_lower), None)
                or (existing[0] if len(existing) == 1 else None)
            )
            if student:
                logger.info("tymeslot: matched student=%s via parent.phone_e164=%s", student.id, phone_e164)

    # 3. Create new student
    if student is None:
        student = await _get_or_create_student(db, parent, source, attendee_name or "Unknown", is_online, email=attendee_email)
        logger.info("tymeslot: created new student=%s phone=%s", student.id, phone_e164)

    return student, parent


def _phone_from_text(text: Optional[str]) -> Optional[str]:
    """Extract the first Israeli mobile number from a free-text field."""
    if not text:
        return None
    m = _PHONE_RE.search(text)
    if not m:
        return None
    # Strip any spaces/dashes so normalize_phone_e164 handles it cleanly
    return re.sub(r'[\s-]', '', m.group(1))


def _name_from_title(title: Optional[str]) -> Optional[str]:
    """Extract student name from meeting title when attendee has no name.

    Handles two patterns:
      "שיעור online with דן כהן"  → "דן כהן"  (Tymeslot auto-title)
      "שיעור מתמטיקה - דן כהן"   → "דן כהן"  (host manually typed)
    """
    if not title:
        return None
    if " with " in title:
        return title.split(" with ", 1)[1].strip() or None
    if " - " in title:
        return title.rsplit(" - ", 1)[1].strip() or None
    return None


def _extract_booking(payload: TymeslotWebhookPayload) -> Optional[TymeslotBooking]:
    if payload.booking:
        return payload.booking
    if payload.data and isinstance(payload.data, dict):
        b = payload.data.get("booking")
        if b:
            return TymeslotBooking(**b)
    return None


def _extract_meeting_as_booking(payload: TymeslotWebhookPayload) -> Optional[TymeslotBooking]:
    """Convert data.meeting (dashboard-created) into TymeslotBooking shape."""
    if not payload.data or not isinstance(payload.data, dict):
        return None
    m = payload.data.get("meeting")
    if not m:
        return None

    a = m.get("attendee") or {}
    cfa = [TymeslotCustomFieldAnswer(**x) for x in (a.get("custom_field_answers") or [])]
    # Phone fallback: description field lets the tutor write e.g. "0522574817" or "tel: 052-257-4817"
    phone = a.get("phone") or _phone_from_text(m.get("description")) or _phone_from_text(a.get("message"))
    # Name fallback: extract from title when no attendee (host-created meetings without a guest)
    title = m.get("title") or m.get("summary") or ""
    name = a.get("name") or _name_from_title(title)
    attendee = TymeslotAttendee(
        name=name,
        email=a.get("email"),
        phone=phone,
        timezone=a.get("timezone"),
        custom_field_answers=cfa,
    )

    location_kind = m.get("location_kind", "")
    video = m.get("video") or {}
    urls = m.get("urls") or {}
    loc_str = m.get("location") or ""
    is_online = location_kind in ("online", "video") or bool(isinstance(video, dict) and (video.get("join_url") or video.get("url")))
    zoom_link = (
        (video.get("join_url") or video.get("url") if isinstance(video, dict) else None)
        or urls.get("meeting")
        or (loc_str if loc_str.startswith("http") else None)
    )
    # Use one-time slugs when no series present so TRIAL_SLUGS detection works
    is_one_time = not payload.data.get("series")
    if is_one_time:
        slug = "single-online" if is_online else "one-time-class"
    else:
        slug = "online" if is_online else "in-person"

    return TymeslotBooking(
        id=m.get("uid") or m.get("id"),
        uid=m.get("uid"),
        meeting_type=TymeslotMeetingType(slug=slug),
        attendee=attendee,
        start_time=m.get("start_time"),
        end_time=m.get("end_time"),
        duration=m.get("duration"),
        location=m.get("location"),
        video_call_url=zoom_link,
    )


def _zoom_link(booking: TymeslotBooking) -> Optional[str]:
    if booking.zoom_join_url:
        return booking.zoom_join_url
    if booking.video_call_url:
        return booking.video_call_url
    loc = booking.location
    if isinstance(loc, dict):
        return loc.get("join_url") or loc.get("url")
    return None


def _meeting_type_slug(booking: TymeslotBooking) -> str:
    if booking.meeting_type and booking.meeting_type.slug:
        return booking.meeting_type.slug
    return ""


_ISRAEL_TZ = ZoneInfo("Asia/Jerusalem")


async def handle_booking_created(db: AsyncSession, payload: TymeslotWebhookPayload) -> None:
    booking = _extract_booking(payload)
    if not booking:
        logger.warning("tymeslot booking.created: no booking object found in payload")
        return

    booking_id = booking.id or booking.uid
    if not booking_id:
        logger.warning("tymeslot booking.created: no booking id")
        return

    # Idempotency check — upgrade tentative → scheduled if meeting.requested preceded this
    existing_result = await db.execute(
        select(Lesson).where(Lesson.tymeslot_booking_id == booking_id)
    )
    existing_lesson = existing_result.scalar_one_or_none()
    if existing_lesson:
        if existing_lesson.status == LessonStatus.tentative:
            slug = _meeting_type_slug(booking)
            is_online = slug in ONLINE_SLUGS
            existing_lesson.status = LessonStatus.scheduled
            existing_lesson.zoom_link = _zoom_link(booking)
            if is_online:
                existing_lesson.location = LessonLocation.online
            await db.flush()
            logger.info(
                "tymeslot booking.created: upgraded tentative lesson=%s booking_id=%s",
                existing_lesson.id, booking_id,
            )
        else:
            logger.info("tymeslot booking.created: already processed booking_id=%s", booking_id)
        return

    attendee = booking.attendee
    if not attendee:
        logger.warning("tymeslot booking.created: no attendee in payload, booking_id=%s", booking_id)
        return

    raw_phone = (attendee.resolved_phone() or "").strip()
    phone_e164 = normalize_phone_e164(raw_phone) if raw_phone else None
    attendee_email = (attendee.email or "").strip() or None

    if not phone_e164:
        # Email fallback: try to find existing parent by email
        if attendee_email:
            email_result = await db.execute(
                select(Parent).where(Parent.email == attendee_email)
            )
            parent_by_email = email_result.scalar_one_or_none()
            if parent_by_email:
                logger.info(
                    "tymeslot booking.created: no phone, matched parent by email. booking_id=%s email=%s",
                    booking_id, attendee_email,
                )
                phone_e164 = parent_by_email.phone_e164
            else:
                logger.warning(
                    "tymeslot booking.created: no phone and no matching parent email, cannot create lead. booking_id=%s email=%s",
                    booking_id, attendee_email,
                )
                return
        else:
            logger.warning(
                "tymeslot booking.created: no phone and no email, cannot create lead. booking_id=%s",
                booking_id,
            )
            return

    slug = _meeting_type_slug(booking)
    is_trial = slug in TRIAL_SLUGS
    is_online = slug in ONLINE_SLUGS
    zoom_link = _zoom_link(booking)

    source = await _get_or_create_tymeslot_source(db)
    student, parent = await _resolve_student(
        db, phone_e164, attendee.name or "Unknown", attendee_email, source, is_online, is_trial
    )

    if student.status not in (StudentStatus.active, StudentStatus.after_trial_lesson):
        if is_trial:
            student.status = StudentStatus.trial_lesson
        else:
            student.status = StudentStatus.active

    scheduled_at = None
    if booking.start_time:
        try:
            scheduled_at = datetime.fromisoformat(booking.start_time.replace("Z", "+00:00"))
        except ValueError:
            logger.warning("tymeslot: could not parse start_time=%s", booking.start_time)

    lesson = Lesson(
        student_id=student.id,
        scheduled_at=scheduled_at or datetime.now(timezone.utc),
        duration_minutes=booking.duration or 60,
        status=LessonStatus.scheduled,
        location=LessonLocation.online if is_online else LessonLocation.student_place,
        lesson_rate=student.lesson_rate,
        tymeslot_booking_id=booking_id,
        zoom_link=zoom_link,
        extra={"meeting_type_slug": slug, "is_trial": is_trial},
    )
    db.add(lesson)
    await db.flush()
    logger.info(
        "tymeslot booking.created: lesson=%s student=%s booking_id=%s",
        lesson.id, student.id, booking_id,
    )


async def handle_meeting_requested(db: AsyncSession, payload: TymeslotWebhookPayload) -> None:
    """Handle meeting.requested: student requested a booking that needs tutor approval.

    Creates a tentative lesson immediately so it appears in the CRM. When the
    tutor approves, Tymeslot fires meeting.created which upgrades it to scheduled.
    If rejected, meeting.cancelled cancels it.
    """
    if not payload.data or not isinstance(payload.data, dict):
        return
    m = payload.data.get("meeting") or {}
    title = (m.get("title") or m.get("summary") or "").strip()
    if not title.startswith(DASHBOARD_MEETING_TITLE_PREFIX):
        logger.info(
            "tymeslot meeting.requested: skipped — title %r does not start with %r",
            title, DASHBOARD_MEETING_TITLE_PREFIX,
        )
        return

    booking = _extract_meeting_as_booking(payload)
    if not booking:
        logger.warning("tymeslot meeting.requested: could not extract meeting data")
        return

    booking_id = booking.id or booking.uid
    if not booking_id:
        logger.warning("tymeslot meeting.requested: no booking id")
        return

    existing = await db.execute(select(Lesson).where(Lesson.tymeslot_booking_id == booking_id))
    if existing.scalar_one_or_none():
        logger.info("tymeslot meeting.requested: already processed booking_id=%s", booking_id)
        return

    attendee = booking.attendee
    if not attendee:
        return

    raw_phone = (attendee.resolved_phone() or "").strip()
    phone_e164 = normalize_phone_e164(raw_phone) if raw_phone else None
    attendee_email = (attendee.email or "").strip() or None

    if not phone_e164:
        if attendee_email:
            email_result = await db.execute(select(Parent).where(Parent.email == attendee_email))
            parent_by_email = email_result.scalar_one_or_none()
            if parent_by_email:
                phone_e164 = parent_by_email.phone_e164
            else:
                logger.warning(
                    "tymeslot meeting.requested: no phone/email match, booking_id=%s", booking_id
                )
                return
        else:
            logger.warning("tymeslot meeting.requested: no phone, booking_id=%s", booking_id)
            return

    slug = _meeting_type_slug(booking)
    is_trial = slug in TRIAL_SLUGS
    is_online = slug in ONLINE_SLUGS

    source = await _get_or_create_tymeslot_source(db)
    student, _parent = await _resolve_student(
        db, phone_e164, attendee.name or "Unknown", attendee_email, source, is_online, is_trial
    )

    if student.status not in (StudentStatus.active, StudentStatus.after_trial_lesson):
        if is_trial:
            student.status = StudentStatus.trial_lesson
        else:
            student.status = StudentStatus.active

    scheduled_at = None
    if booking.start_time:
        try:
            scheduled_at = datetime.fromisoformat(booking.start_time.replace("Z", "+00:00"))
        except ValueError:
            logger.warning("tymeslot: could not parse start_time=%s", booking.start_time)

    lesson = Lesson(
        student_id=student.id,
        scheduled_at=scheduled_at or datetime.now(timezone.utc),
        duration_minutes=booking.duration or 60,
        status=LessonStatus.tentative,
        location=LessonLocation.online if is_online else LessonLocation.student_place,
        lesson_rate=student.lesson_rate,
        tymeslot_booking_id=booking_id,
        zoom_link=None,
        extra={"meeting_type_slug": slug, "is_trial": is_trial},
    )
    db.add(lesson)
    await db.flush()
    logger.info(
        "tymeslot meeting.requested: lesson=%s student=%s booking_id=%s (tentative)",
        lesson.id, student.id, booking_id,
    )


async def handle_meeting_created(db: AsyncSession, payload: TymeslotWebhookPayload) -> None:
    """Handle meeting.created (dashboard-created meetings) by adapting to booking flow.

    Only processes meetings whose title starts with DASHBOARD_MEETING_TITLE_PREFIX ("שיעור").
    Write the student's phone in the meeting description to enable lead matching.
    """
    title = ""
    if payload.data and isinstance(payload.data, dict):
        m = payload.data.get("meeting") or {}
        title = (m.get("title") or m.get("summary") or "").strip()

    if not title.startswith(DASHBOARD_MEETING_TITLE_PREFIX):
        logger.info(
            "tymeslot meeting.created: skipped — title %r does not start with %r",
            title, DASHBOARD_MEETING_TITLE_PREFIX,
        )
        return

    booking = _extract_meeting_as_booking(payload)
    if not booking:
        logger.warning("tymeslot meeting.created: could not extract meeting data")
        return
    adapted = TymeslotWebhookPayload(event="booking.created", booking=booking)
    await handle_booking_created(db, adapted)


async def handle_series_requested(db: AsyncSession, payload: TymeslotWebhookPayload) -> None:
    """Handle meeting.series_requested: student requested a recurring series pending approval.

    Creates tentative lessons for each session so they appear in the CRM immediately.
    When the tutor approves, meeting.series_created upgrades them to scheduled.
    """
    if not payload.data or not isinstance(payload.data, dict):
        return
    m = payload.data.get("meeting") or {}
    title = (m.get("title") or m.get("summary") or "").strip()
    if not title.startswith(DASHBOARD_MEETING_TITLE_PREFIX):
        logger.info(
            "tymeslot meeting.series_requested: skipped — title %r does not start with %r",
            title, DASHBOARD_MEETING_TITLE_PREFIX,
        )
        return
    series = payload.data.get("series")
    if not m or not series:
        logger.warning("tymeslot meeting.series_requested: missing meeting or series data")
        return
    sessions = series.get("sessions") or []
    if not sessions:
        logger.warning("tymeslot meeting.series_requested: no sessions")
        return

    a = m.get("attendee") or {}
    cfa = [TymeslotCustomFieldAnswer(**x) for x in (a.get("custom_field_answers") or [])]
    attendee = TymeslotAttendee(
        name=a.get("name"), email=a.get("email"), phone=a.get("phone"),
        timezone=a.get("timezone"), custom_field_answers=cfa,
    )

    raw_phone = (attendee.resolved_phone() or "").strip()
    phone_e164 = normalize_phone_e164(raw_phone) if raw_phone else None
    attendee_email = (attendee.email or "").strip() or None

    if not phone_e164:
        if attendee_email:
            email_result = await db.execute(select(Parent).where(Parent.email == attendee_email))
            parent_by_email = email_result.scalar_one_or_none()
            if parent_by_email:
                phone_e164 = parent_by_email.phone_e164
            else:
                logger.warning("tymeslot series_requested: no phone/email match, skipping. series_id=%s", series.get("id"))
                return
        else:
            logger.warning("tymeslot series_requested: no phone and no email, skipping. series_id=%s", series.get("id"))
            return

    location_kind = m.get("location_kind", "")
    video = m.get("video") or {}
    is_online = location_kind in ("online", "video") or bool(isinstance(video, dict) and (video.get("join_url") or video.get("url")))
    duration = m.get("duration") or 60
    series_id = series.get("id")

    source = await _get_or_create_tymeslot_source(db)
    student, _parent = await _resolve_student(
        db, phone_e164, attendee.name or "Unknown", attendee_email, source, is_online, is_trial=False
    )

    if student.status not in (StudentStatus.active, StudentStatus.after_trial_lesson):
        student.status = StudentStatus.active

    for session in sessions:
        session_uid = session.get("meeting_uid")
        if not session_uid:
            continue
        existing = await db.execute(select(Lesson).where(Lesson.tymeslot_booking_id == session_uid))
        if existing.scalar_one_or_none():
            logger.info("tymeslot series_requested: already exists session=%s", session_uid)
            continue
        start_str = session.get("start")
        scheduled_at = None
        if start_str:
            try:
                scheduled_at = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
            except ValueError:
                pass
        lesson = Lesson(
            student_id=student.id,
            scheduled_at=scheduled_at or datetime.now(timezone.utc),
            duration_minutes=duration,
            status=LessonStatus.tentative,
            location=LessonLocation.online if is_online else LessonLocation.student_place,
            lesson_rate=student.lesson_rate,
            tymeslot_booking_id=session_uid,
            zoom_link=None,
            extra={"is_trial": False, "series_id": series_id},
        )
        db.add(lesson)
        await db.flush()
        logger.info("tymeslot series_requested: lesson=%s session=%s (tentative)", lesson.id, session_uid)


async def handle_series_created(db: AsyncSession, payload: TymeslotWebhookPayload) -> None:
    """Handle meeting.series_created: create one lesson per session in the series.

    Only processes meetings whose title starts with DASHBOARD_MEETING_TITLE_PREFIX ("שיעור").
    """
    if not payload.data or not isinstance(payload.data, dict):
        logger.warning("tymeslot meeting.series_created: no data")
        return
    m = payload.data.get("meeting")
    title = ((m or {}).get("title") or (m or {}).get("summary") or "").strip()
    if not title.startswith(DASHBOARD_MEETING_TITLE_PREFIX):
        logger.info(
            "tymeslot meeting.series_created: skipped — title %r does not start with %r",
            title, DASHBOARD_MEETING_TITLE_PREFIX,
        )
        return
    series = payload.data.get("series")
    if not m or not series:
        logger.warning("tymeslot meeting.series_created: missing meeting or series data")
        return
    sessions = series.get("sessions") or []
    if not sessions:
        logger.warning("tymeslot meeting.series_created: no sessions")
        return

    a = m.get("attendee") or {}
    cfa = [TymeslotCustomFieldAnswer(**x) for x in (a.get("custom_field_answers") or [])]
    attendee = TymeslotAttendee(
        name=a.get("name"), email=a.get("email"), phone=a.get("phone"),
        timezone=a.get("timezone"), custom_field_answers=cfa,
    )

    raw_phone = (attendee.resolved_phone() or "").strip()
    phone_e164 = normalize_phone_e164(raw_phone) if raw_phone else None
    attendee_email = (attendee.email or "").strip() or None

    if not phone_e164:
        if attendee_email:
            email_result = await db.execute(select(Parent).where(Parent.email == attendee_email))
            parent_by_email = email_result.scalar_one_or_none()
            if parent_by_email:
                phone_e164 = parent_by_email.phone_e164
            else:
                logger.warning("tymeslot series: no phone/email match, skipping. series_id=%s", series.get("id"))
                return
        else:
            logger.warning("tymeslot series: no phone and no email, skipping. series_id=%s", series.get("id"))
            return

    location_kind = m.get("location_kind", "")
    video = m.get("video") or {}
    is_online = location_kind in ("online", "video") or bool(isinstance(video, dict) and (video.get("join_url") or video.get("url")))
    duration = m.get("duration") or 60
    series_id = series.get("id")

    source = await _get_or_create_tymeslot_source(db)
    student, parent = await _resolve_student(
        db, phone_e164, attendee.name or "Unknown", attendee_email, source, is_online, is_trial=False
    )

    if student.status not in (StudentStatus.active, StudentStatus.after_trial_lesson):
        student.status = StudentStatus.active

    # Build RecurringSchedule from first session's start time (IST)
    first_start_str = sessions[0].get("start") if sessions else None
    recurring = None
    if first_start_str:
        try:
            first_start_utc = datetime.fromisoformat(first_start_str.replace("Z", "+00:00"))
            first_start_ist = first_start_utc.astimezone(_ISRAEL_TZ)
            last_start_str = sessions[-1].get("start") if len(sessions) > 1 else None
            last_start_ist = None
            if last_start_str:
                last_start_utc = datetime.fromisoformat(last_start_str.replace("Z", "+00:00"))
                last_start_ist = last_start_utc.astimezone(_ISRAEL_TZ)
            # Israeli weekday: Sun=0..Sat=6
            weekday = (first_start_ist.weekday() + 1) % 7
            lesson_time = first_start_ist.strftime("%H:%M")
            recurring = RecurringSchedule(
                student_id=student.id,
                weekday=weekday,
                lesson_time=lesson_time,
                duration_minutes=duration,
                starts_on=first_start_ist.replace(tzinfo=None),
                ends_on=last_start_ist.replace(tzinfo=None) if last_start_ist else None,
            )
            db.add(recurring)
            await db.flush()
            logger.info("tymeslot series: recurring_schedule=%s for student=%s", recurring.id, student.id)
        except (ValueError, AttributeError):
            logger.warning("tymeslot series: could not create recurring schedule")

    for session in sessions:
        session_uid = session.get("meeting_uid")
        if not session_uid:
            continue
        existing = await db.execute(select(Lesson).where(Lesson.tymeslot_booking_id == session_uid))
        existing_lesson = existing.scalar_one_or_none()
        if existing_lesson:
            if existing_lesson.status == LessonStatus.tentative:
                existing_lesson.status = LessonStatus.scheduled
                existing_lesson.zoom_link = session.get("join_url")
                existing_lesson.schedule_id = recurring.id if recurring else existing_lesson.schedule_id
                if is_online:
                    existing_lesson.location = LessonLocation.online
                await db.flush()
                logger.info("tymeslot series: upgraded tentative lesson=%s session=%s", existing_lesson.id, session_uid)
            continue
        start_str = session.get("start")
        scheduled_at = None
        if start_str:
            try:
                scheduled_at = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
            except ValueError:
                pass
        zoom_link = session.get("join_url")
        lesson = Lesson(
            student_id=student.id,
            schedule_id=recurring.id if recurring else None,
            scheduled_at=scheduled_at or datetime.now(timezone.utc),
            duration_minutes=duration,
            status=LessonStatus.scheduled,
            location=LessonLocation.online if is_online else LessonLocation.student_place,
            lesson_rate=student.lesson_rate,
            tymeslot_booking_id=session_uid,
            zoom_link=zoom_link,
            extra={"is_trial": False, "series_id": series_id},
        )
        db.add(lesson)
        await db.flush()
        logger.info("tymeslot series: lesson=%s session=%s", lesson.id, session_uid)


async def handle_series_cancelled(db: AsyncSession, payload: TymeslotWebhookPayload) -> None:
    """Handle meeting.series_cancelled: cancel all lessons in the series."""
    if not payload.data or not isinstance(payload.data, dict):
        return
    series = payload.data.get("series") or {}
    sessions = series.get("sessions") or []
    cancelled_count = 0
    schedule_ids: set[str] = set()
    for session in sessions:
        session_uid = session.get("meeting_uid")
        if not session_uid:
            continue
        result = await db.execute(select(Lesson).where(Lesson.tymeslot_booking_id == session_uid))
        lesson = result.scalar_one_or_none()
        if lesson:
            if lesson.status != LessonStatus.canceled:
                lesson.status = LessonStatus.canceled
                lesson.cancel_initiator = CancelInitiator.student
                await db.flush()
                cancelled_count += 1
                logger.info("tymeslot series cancelled: lesson=%s session=%s", lesson.id, session_uid)
            if lesson.schedule_id:
                schedule_ids.add(lesson.schedule_id)
    if not cancelled_count:
        logger.warning("tymeslot series cancelled: no lessons found for series_id=%s", series.get("id"))
    if schedule_ids:
        yesterday = datetime.now(timezone.utc).date() - timedelta(days=1)
        ends = datetime(yesterday.year, yesterday.month, yesterday.day)
        for schedule_id in schedule_ids:
            sched_result = await db.execute(
                select(RecurringSchedule).where(RecurringSchedule.id == schedule_id)
            )
            schedule = sched_result.scalar_one_or_none()
            if schedule and schedule.ends_on is None:
                schedule.ends_on = ends
                await db.flush()
                logger.info("tymeslot series cancelled: soft-ended schedule=%s", schedule_id)


async def handle_booking_cancelled(db: AsyncSession, payload: TymeslotWebhookPayload) -> None:
    booking = _extract_booking(payload) or _extract_meeting_as_booking(payload)
    if not booking:
        return

    booking_id = booking.id or booking.uid
    result = await db.execute(
        select(Lesson).where(Lesson.tymeslot_booking_id == booking_id)
    )
    lesson = result.scalar_one_or_none()
    if not lesson:
        logger.warning("tymeslot booking.cancelled: lesson not found for booking_id=%s", booking_id)
        return

    lesson.status = LessonStatus.canceled
    lesson.cancel_initiator = CancelInitiator.student

    is_series_cancel = bool(booking.series_id and not booking.is_part_of_series)
    if is_series_cancel:
        student_result = await db.execute(
            select(Student).where(Student.id == lesson.student_id)
        )
        student = student_result.scalar_one_or_none()
        if student:
            student.status = StudentStatus.inactive
            logger.info("tymeslot: series cancelled → student %s set to inactive", student.id)

    await db.flush()
    logger.info("tymeslot booking.cancelled: lesson=%s booking_id=%s", lesson.id, booking_id)


async def handle_booking_rescheduled(db: AsyncSession, payload: TymeslotWebhookPayload) -> None:
    booking = _extract_booking(payload) or _extract_meeting_as_booking(payload)
    if not booking:
        return

    booking_id = booking.id or booking.uid
    result = await db.execute(
        select(Lesson).where(Lesson.tymeslot_booking_id == booking_id)
    )
    lesson = result.scalar_one_or_none()
    if not lesson:
        logger.warning("tymeslot booking.rescheduled: lesson not found for booking_id=%s", booking_id)
        return

    if booking.start_time:
        try:
            lesson.scheduled_at = datetime.fromisoformat(booking.start_time.replace("Z", "+00:00"))
            lesson.reminder_sent_at = None  # reset so reminder fires again
        except ValueError:
            logger.warning("tymeslot: could not parse rescheduled start_time=%s", booking.start_time)

    await db.flush()
    logger.info("tymeslot booking.rescheduled: lesson=%s booking_id=%s", lesson.id, booking_id)


async def get_settings(db: AsyncSession) -> NotificationSettings:
    result = await db.execute(select(NotificationSettings).limit(1))
    settings = result.scalar_one_or_none()
    if settings is None:
        settings = NotificationSettings()
        db.add(settings)
        await db.flush()
    return settings


async def update_settings(db: AsyncSession, **kwargs) -> NotificationSettings:
    settings = await get_settings(db)
    for key, value in kwargs.items():
        if hasattr(settings, key):
            setattr(settings, key, value)
    await db.flush()
    return settings
