from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.lead import Lesson, LessonStatus


async def create_lesson(
    db: AsyncSession,
    student_id: str,
    scheduled_at: datetime,
    duration_minutes: int = 60,
    status: LessonStatus = LessonStatus.scheduled,
    lesson_rate: Optional[float] = None,
    notes: Optional[str] = None,
) -> Lesson:
    async with db.begin():
        lesson = Lesson(
            student_id=student_id,
            scheduled_at=scheduled_at,
            duration_minutes=duration_minutes,
            status=status,
            lesson_rate=lesson_rate if lesson_rate else None,
            notes=notes.strip() if notes else None,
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
    notes: Optional[str] = None,
) -> Lesson:
    async with db.begin():
        result = await db.execute(select(Lesson).where(Lesson.id == lesson_id))
        lesson = result.scalar_one_or_none()
        if not lesson:
            raise ValueError("שיעור לא נמצא")
        lesson.scheduled_at = scheduled_at
        lesson.duration_minutes = duration_minutes
        lesson.status = status
        lesson.lesson_rate = lesson_rate if lesson_rate else None
        lesson.notes = notes.strip() if notes else None
    return lesson


async def delete_lesson(db: AsyncSession, lesson_id: str) -> str:
    async with db.begin():
        result = await db.execute(select(Lesson).where(Lesson.id == lesson_id))
        lesson = result.scalar_one_or_none()
        if not lesson:
            raise ValueError("שיעור לא נמצא")
        student_id = lesson.student_id
        await db.delete(lesson)
    return student_id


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
