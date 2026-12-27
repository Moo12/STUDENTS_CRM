from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.lead import CancelCharge, CancelInitiator, Lesson, LessonLocation, LessonStatus, Parent, PaymentMethod, PaymentStatus, RecurringSchedule, Student

SCHEDULE_HORIZON_WEEKS = 8

# Israeli weekday convention: 0=Sun, 1=Mon, 2=Tue, 3=Wed, 4=Thu, 5=Fri, 6=Sat
WEEKDAY_LABELS = ["ראשון", "שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת"]


def _our_wd_to_python(our_wd: int) -> int:
    """Convert 0=Sun..6=Sat to Python's 0=Mon..6=Sun."""
    return (our_wd + 6) % 7


async def _generate_lessons_for_schedule(
    db: AsyncSession,
    schedule: RecurringSchedule,
    from_date: Optional[date] = None,
) -> None:
    today = datetime.utcnow().date()
    horizon = today + timedelta(weeks=SCHEDULE_HORIZON_WEEKS)

    starts_on = schedule.starts_on.date() if hasattr(schedule.starts_on, "date") else schedule.starts_on
    start_date = from_date if from_date else starts_on
    start_date = max(start_date, starts_on)

    ends_on_date = schedule.ends_on.date() if schedule.ends_on and hasattr(schedule.ends_on, "date") else (schedule.ends_on if schedule.ends_on else None)
    end_date = min(ends_on_date, horizon) if ends_on_date else horizon

    if start_date > end_date:
        return

    hour, minute = map(int, schedule.lesson_time.split(":"))
    target_python_wd = _our_wd_to_python(schedule.weekday)
    days_ahead = (target_python_wd - start_date.weekday()) % 7
    d = start_date + timedelta(days=days_ahead)

    while d <= end_date:
        scheduled_at = datetime(d.year, d.month, d.day, hour, minute)
        lesson = Lesson(
            student_id=schedule.student_id,
            schedule_id=schedule.id,
            scheduled_at=scheduled_at,
            duration_minutes=schedule.duration_minutes,
            status=LessonStatus.scheduled,
            lesson_rate=schedule.lesson_rate,
        )
        db.add(lesson)
        d += timedelta(weeks=1)


async def create_schedule(
    db: AsyncSession,
    student_id: str,
    weekday: int,
    lesson_time: str,
    duration_minutes: int = 60,
    lesson_rate: Optional[float] = None,
    starts_on: Optional[date] = None,
) -> RecurringSchedule:
    if starts_on is None:
        starts_on = datetime.utcnow().date()
    async with db.begin():
        schedule = RecurringSchedule(
            student_id=student_id,
            weekday=weekday,
            lesson_time=lesson_time,
            duration_minutes=duration_minutes,
            lesson_rate=lesson_rate,
            starts_on=datetime(starts_on.year, starts_on.month, starts_on.day),
        )
        db.add(schedule)
        await db.flush()
        await _generate_lessons_for_schedule(db, schedule)
    return schedule


async def update_schedule(
    db: AsyncSession,
    schedule_id: str,
    weekday: int,
    lesson_time: str,
    duration_minutes: int = 60,
    lesson_rate: Optional[float] = None,
    starts_on: Optional[date] = None,
) -> RecurringSchedule:
    today = datetime.utcnow().date()
    tomorrow = today + timedelta(days=1)

    async with db.begin():
        result = await db.execute(select(RecurringSchedule).where(RecurringSchedule.id == schedule_id))
        old_schedule = result.scalar_one_or_none()
        if not old_schedule:
            raise ValueError("לוח זמנים לא נמצא")

        student_id = old_schedule.student_id

        old_schedule.ends_on = datetime(today.year, today.month, today.day)

        future_result = await db.execute(
            select(Lesson).where(
                Lesson.schedule_id == schedule_id,
                Lesson.scheduled_at >= datetime(tomorrow.year, tomorrow.month, tomorrow.day),
                Lesson.status == LessonStatus.scheduled,
            )
        )
        for lesson in future_result.scalars():
            await db.delete(lesson)

        new_starts = starts_on if starts_on else tomorrow
        new_schedule = RecurringSchedule(
            student_id=student_id,
            weekday=weekday,
            lesson_time=lesson_time,
            duration_minutes=duration_minutes,
            lesson_rate=lesson_rate,
            starts_on=datetime(new_starts.year, new_starts.month, new_starts.day),
        )
        db.add(new_schedule)
        await db.flush()
        await _generate_lessons_for_schedule(db, new_schedule, from_date=tomorrow)

    return new_schedule


async def delete_schedule(db: AsyncSession, schedule_id: str) -> str:
    today = datetime.utcnow().date()
    tomorrow = today + timedelta(days=1)

    async with db.begin():
        result = await db.execute(select(RecurringSchedule).where(RecurringSchedule.id == schedule_id))
        schedule = result.scalar_one_or_none()
        if not schedule:
            raise ValueError("לוח זמנים לא נמצא")

        student_id = schedule.student_id

        future_result = await db.execute(
            select(Lesson).where(
                Lesson.schedule_id == schedule_id,
                Lesson.scheduled_at >= datetime(tomorrow.year, tomorrow.month, tomorrow.day),
                Lesson.status == LessonStatus.scheduled,
            )
        )
        for lesson in future_result.scalars():
            await db.delete(lesson)

        yesterday = today - timedelta(days=1)
        schedule.ends_on = datetime(yesterday.year, yesterday.month, yesterday.day)

    return student_id


async def get_active_schedules_for_student(db: AsyncSession, student_id: str) -> list[RecurringSchedule]:
    today = datetime.utcnow().date()
    result = await db.execute(
        select(RecurringSchedule)
        .where(
            RecurringSchedule.student_id == student_id,
            or_(
                RecurringSchedule.ends_on.is_(None),
                RecurringSchedule.ends_on >= today,
            ),
        )
        .order_by(RecurringSchedule.weekday, RecurringSchedule.lesson_time)
    )
    return list(result.scalars().all())


async def create_lesson(
    db: AsyncSession,
    student_id: str,
    scheduled_at: datetime,
    duration_minutes: int = 60,
    status: LessonStatus = LessonStatus.scheduled,
    lesson_rate: Optional[float] = None,
    location: Optional[LessonLocation] = None,
    zoom_link: Optional[str] = None,
    notes: Optional[str] = None,
    cancel_initiator: Optional[CancelInitiator] = None,
    cancel_charge: Optional[CancelCharge] = None,
    cancel_reason: Optional[str] = None,
    notify_whatsapp: bool = True,
    payment_status: PaymentStatus = PaymentStatus.unpaid,
    payment_method: Optional[PaymentMethod] = None,
) -> Lesson:
    is_canceled = status == LessonStatus.canceled
    async with db.begin():
        lesson = Lesson(
            student_id=student_id,
            scheduled_at=scheduled_at,
            duration_minutes=duration_minutes,
            status=status,
            lesson_rate=lesson_rate if lesson_rate else None,
            location=location,
            zoom_link=zoom_link.strip() if zoom_link else None,
            notes=notes.strip() if notes else None,
            cancel_initiator=cancel_initiator if is_canceled else None,
            cancel_charge=cancel_charge if is_canceled else None,
            cancel_reason=cancel_reason.strip() if (is_canceled and cancel_reason) else None,
            notify_whatsapp=notify_whatsapp,
            payment_status=payment_status,
            payment_method=payment_method,
        )
        db.add(lesson)
        await db.flush()
    return lesson


async def update_lesson(
    db: AsyncSession,
    lesson_id: str,
    scheduled_at: datetime,
    duration_minutes: int = 60,
    status: LessonStatus = LessonStatus.scheduled,
    lesson_rate: Optional[float] = None,
    location: Optional[LessonLocation] = None,
    zoom_link: Optional[str] = None,
    notes: Optional[str] = None,
    cancel_initiator: Optional[CancelInitiator] = None,
    cancel_charge: Optional[CancelCharge] = None,
    cancel_reason: Optional[str] = None,
    notify_whatsapp: bool = True,
    payment_status: PaymentStatus = PaymentStatus.unpaid,
    payment_method: Optional[PaymentMethod] = None,
) -> Lesson:
    is_canceled = status == LessonStatus.canceled
    async with db.begin():
        result = await db.execute(select(Lesson).where(Lesson.id == lesson_id))
        lesson = result.scalar_one_or_none()
        if not lesson:
            raise ValueError("שיעור לא נמצא")
        lesson.scheduled_at = scheduled_at
        lesson.duration_minutes = duration_minutes
        lesson.status = status
        lesson.lesson_rate = lesson_rate if lesson_rate else None
        lesson.location = location
        lesson.zoom_link = zoom_link.strip() if zoom_link else None
        lesson.notes = notes.strip() if notes else None
        lesson.cancel_initiator = cancel_initiator if is_canceled else None
        lesson.cancel_charge = cancel_charge if is_canceled else None
        lesson.cancel_reason = cancel_reason.strip() if (is_canceled and cancel_reason) else None
        lesson.notify_whatsapp = notify_whatsapp
        lesson.payment_status = payment_status
        lesson.payment_method = payment_method
    return lesson


async def bulk_mark_paid(
    db: AsyncSession,
    lesson_ids: list[str],
    payment_method: Optional[PaymentMethod],
) -> int:
    async with db.begin():
        result = await db.execute(select(Lesson).where(Lesson.id.in_(lesson_ids)))
        lessons = result.scalars().all()
        for lesson in lessons:
            lesson.payment_status = PaymentStatus.paid
            lesson.payment_method = payment_method
    return len(lessons)


async def delete_lesson(db: AsyncSession, lesson_id: str) -> str:
    async with db.begin():
        result = await db.execute(select(Lesson).where(Lesson.id == lesson_id))
        lesson = result.scalar_one_or_none()
        if not lesson:
            raise ValueError("שיעור לא נמצא")
        student_id = lesson.student_id
        await db.delete(lesson)
    return student_id


async def get_lessons_in_date_range(
    db: AsyncSession, start_date: "date", end_date: "date"
) -> list[dict]:
    """Return all scheduled lessons within [start_date, end_date] inclusive, with student+parent."""
    start_dt = datetime(start_date.year, start_date.month, start_date.day)
    end_dt = datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59)
    result = await db.execute(
        select(Lesson, Student, Parent)
        .join(Student, Lesson.student_id == Student.id)
        .join(Parent, Student.parent_id == Parent.id)
        .where(Lesson.scheduled_at >= start_dt)
        .where(Lesson.scheduled_at <= end_dt)
        .where(Lesson.status == LessonStatus.scheduled)
        .order_by(Lesson.scheduled_at)
    )
    return [{"lesson": l, "student": s, "parent": p} for l, s, p in result.all()]


async def get_upcoming_lessons_window(db: AsyncSession, hours: int = 24) -> list[dict]:
    """Return scheduled+notify_whatsapp lessons within the next N hours, with student+parent."""
    now = datetime.utcnow()
    window_end = now + timedelta(hours=hours)
    result = await db.execute(
        select(Lesson, Student, Parent)
        .join(Student, Lesson.student_id == Student.id)
        .join(Parent, Student.parent_id == Parent.id)
        .where(Lesson.scheduled_at >= now)
        .where(Lesson.scheduled_at <= window_end)
        .where(Lesson.status == LessonStatus.scheduled)
        .where(Lesson.notify_whatsapp == True)  # noqa: E712
        .order_by(Lesson.scheduled_at)
    )
    return [{"lesson": l, "student": s, "parent": p} for l, s, p in result.all()]


async def get_all_upcoming_lessons(db: AsyncSession, days: int = 28) -> list[dict]:
    """Return all upcoming scheduled lessons in the next N days, with student+parent."""
    now = datetime.utcnow()
    horizon = now + timedelta(days=days)
    result = await db.execute(
        select(Lesson, Student, Parent)
        .join(Student, Lesson.student_id == Student.id)
        .join(Parent, Student.parent_id == Parent.id)
        .where(Lesson.scheduled_at >= now)
        .where(Lesson.scheduled_at <= horizon)
        .where(Lesson.status == LessonStatus.scheduled)
        .order_by(Lesson.scheduled_at)
    )
    return [{"lesson": l, "student": s, "parent": p} for l, s, p in result.all()]


async def get_billing_for_month(db: AsyncSession, year: int, month: int) -> list[dict]:
    """Return completed lessons grouped by student for the given month."""
    import calendar as _cal
    start = datetime(year, month, 1)
    _, last_day = _cal.monthrange(year, month)
    end = datetime(year, month, last_day, 23, 59, 59)
    result = await db.execute(
        select(Lesson, Student, Parent)
        .join(Student, Lesson.student_id == Student.id)
        .join(Parent, Student.parent_id == Parent.id)
        .where(Lesson.scheduled_at >= start)
        .where(Lesson.scheduled_at <= end)
        .where(Lesson.status == LessonStatus.completed)
        .order_by(Student.name, Lesson.scheduled_at)
    )
    rows = result.all()

    students: dict[str, dict] = {}
    for lesson, student, parent in rows:
        sid = student.id
        if sid not in students:
            students[sid] = {"student": student, "parent": parent, "lessons": [], "total": 0.0}
        students[sid]["lessons"].append(lesson)
        rate = float(lesson.lesson_rate or student.lesson_rate or 0)
        students[sid]["total"] += rate * (lesson.duration_minutes / 60)
    return list(students.values())


PENDING_APPROVAL_GRACE_HOURS = 2


async def auto_transition_to_pending(db: AsyncSession) -> int:
    """Move past scheduled lessons (> grace period after end) to pending_approval."""
    cutoff = datetime.utcnow() - timedelta(hours=PENDING_APPROVAL_GRACE_HOURS)
    result = await db.execute(
        select(Lesson).where(
            Lesson.status == LessonStatus.scheduled,
            Lesson.scheduled_at < cutoff,
        )
    )
    lessons = result.scalars().all()
    for lesson in lessons:
        lesson.status = LessonStatus.pending_approval
    if lessons:
        await db.flush()
    return len(lessons)


async def approve_lesson(db: AsyncSession, lesson_id: str) -> Lesson:
    async with db.begin():
        result = await db.execute(select(Lesson).where(Lesson.id == lesson_id))
        lesson = result.scalar_one_or_none()
        if not lesson:
            raise ValueError("שיעור לא נמצא")
        lesson.status = LessonStatus.completed
    return lesson


async def get_pending_approval_lessons(db: AsyncSession) -> list[dict]:
    """Return all pending_approval lessons with student+parent, newest first."""
    result = await db.execute(
        select(Lesson, Student, Parent)
        .join(Student, Lesson.student_id == Student.id)
        .join(Parent, Student.parent_id == Parent.id)
        .where(Lesson.status == LessonStatus.pending_approval)
        .order_by(Student.name, Lesson.scheduled_at.desc())
    )
    return [{"lesson": l, "student": s, "parent": p} for l, s, p in result.all()]


async def get_lessons_for_student(db: AsyncSession, student_id: str) -> list[Lesson]:
    result = await db.execute(
        select(Lesson)
        .where(Lesson.student_id == student_id)
        .order_by(Lesson.scheduled_at.desc())
    )
    all_lessons = list(result.scalars().all())
    now = datetime.utcnow()
    upcoming = sorted(
        [l for l in all_lessons if l.scheduled_at >= now],
        key=lambda l: l.scheduled_at,
    )
    past = [l for l in all_lessons if l.scheduled_at < now]
    return upcoming + past
