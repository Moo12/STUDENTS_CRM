from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models.lead import Lesson, LessonStatus, Parent, PaymentMethod, PaymentStatus, PaymentType, Source, Student


async def get_payments_dashboard(db: AsyncSession) -> dict:
    """Aggregate unpaid lessons for all direct-pay students."""
    result = await db.execute(
        select(Student, Parent, Source)
        .join(Parent, Student.parent_id == Parent.id)
        .join(Source, Student.source_id == Source.id)
        .where(Source.payment_type == PaymentType.direct)
        .options(selectinload(Student.source))
    )
    rows = result.all()
    student_map = {s.id: (s, p, src) for s, p, src in rows}
    student_ids = list(student_map.keys())

    if not student_ids:
        return _empty_dashboard()

    lessons_result = await db.execute(
        select(Lesson).where(
            Lesson.student_id.in_(student_ids),
            Lesson.status == LessonStatus.completed,
        ).order_by(Lesson.scheduled_at)
    )
    lessons = lessons_result.scalars().all()

    # Aggregate per student
    from collections import defaultdict
    student_lessons: dict[str, list[Lesson]] = defaultdict(list)
    for lesson in lessons:
        student_lessons[lesson.student_id].append(lesson)

    students_with_debt = []
    for student_id, s_lessons in student_lessons.items():
        unpaid = [l for l in s_lessons if l.payment_status == PaymentStatus.unpaid]
        if not unpaid:
            continue
        s, p, src = student_map[student_id]
        oldest = min(l.scheduled_at for l in unpaid)
        total_owed = sum(
            float(l.lesson_rate or s.lesson_rate or 0) for l in unpaid
        )
        students_with_debt.append({
            "student": s,
            "parent": p,
            "unpaid_count": len(unpaid),
            "total_owed": total_owed,
            "oldest_unpaid": oldest,
        })

    students_with_debt.sort(key=lambda x: x["oldest_unpaid"])

    # Summary totals
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    total_unpaid = sum(x["total_owed"] for x in students_with_debt)
    unpaid_this_month = sum(
        float(l.lesson_rate or student_map[l.student_id][0].lesson_rate or 0)
        for l in lessons
        if l.payment_status == PaymentStatus.unpaid
        and l.scheduled_at.replace(tzinfo=timezone.utc) >= month_start
    )
    collected_this_month = sum(
        float(l.lesson_rate or student_map[l.student_id][0].lesson_rate or 0)
        for l in lessons
        if l.payment_status == PaymentStatus.paid
        and l.scheduled_at.replace(tzinfo=timezone.utc) >= month_start
    )

    # Per-method breakdown (paid this month)
    method_totals: dict[str, float] = {}
    for l in lessons:
        if l.payment_status == PaymentStatus.paid and l.scheduled_at.replace(tzinfo=timezone.utc) >= month_start:
            method = l.payment_method.value if l.payment_method else "other"
            rate = float(l.lesson_rate or student_map[l.student_id][0].lesson_rate or 0)
            method_totals[method] = method_totals.get(method, 0) + rate

    return {
        "students": students_with_debt,
        "total_unpaid": total_unpaid,
        "unpaid_this_month": unpaid_this_month,
        "collected_this_month": collected_this_month,
        "students_with_debt_count": len(students_with_debt),
        "method_totals": method_totals,
    }


async def get_student_payments(db: AsyncSession, student_id: str) -> Optional[dict]:
    result = await db.execute(
        select(Student, Parent, Source)
        .join(Parent, Student.parent_id == Parent.id)
        .join(Source, Student.source_id == Source.id)
        .where(Student.id == student_id)
    )
    row = result.first()
    if not row:
        return None
    student, parent, source = row

    lessons_result = await db.execute(
        select(Lesson)
        .where(
            Lesson.student_id == student_id,
            Lesson.status == LessonStatus.completed,
        )
        .order_by(Lesson.scheduled_at.desc())
    )
    lessons = lessons_result.scalars().all()

    # Group by year-month
    from collections import defaultdict
    months: dict[str, list[Lesson]] = defaultdict(list)
    for lesson in lessons:
        key = lesson.scheduled_at.strftime("%Y-%m")
        months[key].append(lesson)

    month_groups = []
    for key in sorted(months.keys(), reverse=True):
        m_lessons = months[key]
        total = sum(float(l.lesson_rate or student.lesson_rate or 0) for l in m_lessons)
        paid = sum(float(l.lesson_rate or student.lesson_rate or 0) for l in m_lessons if l.payment_status == PaymentStatus.paid)
        unpaid_count = sum(1 for l in m_lessons if l.payment_status == PaymentStatus.unpaid)
        dt = datetime.strptime(key, "%Y-%m")
        month_groups.append({
            "key": key,
            "label": _month_label(dt),
            "lessons": m_lessons,
            "total": total,
            "paid": paid,
            "unpaid_count": unpaid_count,
        })

    total_unpaid = sum(
        float(l.lesson_rate or student.lesson_rate or 0)
        for l in lessons if l.payment_status == PaymentStatus.unpaid
    )
    total_paid = sum(
        float(l.lesson_rate or student.lesson_rate or 0)
        for l in lessons if l.payment_status == PaymentStatus.paid
    )

    return {
        "student": student,
        "parent": parent,
        "source": source,
        "month_groups": month_groups,
        "total_unpaid": total_unpaid,
        "total_paid": total_paid,
        "all_lessons": lessons,
    }


async def set_default_payment_method(
    db: AsyncSession, student_id: str, method: Optional[PaymentMethod]
) -> None:
    async with db.begin():
        result = await db.execute(select(Student).where(Student.id == student_id))
        student = result.scalar_one_or_none()
        if student:
            student.default_payment_method = method


def _empty_dashboard() -> dict:
    return {
        "students": [],
        "total_unpaid": 0,
        "unpaid_this_month": 0,
        "collected_this_month": 0,
        "students_with_debt_count": 0,
        "method_totals": {},
    }


_HEBREW_MONTHS = ["ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
                   "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר"]


def _month_label(dt: datetime) -> str:
    return f"{_HEBREW_MONTHS[dt.month - 1]} {dt.year}"
