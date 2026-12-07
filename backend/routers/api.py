from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.database import get_db
from backend.middleware.auth import verify_webhook_secret
from backend.models.lead import Lesson, LessonStatus, Parent, Student
from backend.schemas.api import StudentSearchResult
from backend.services import lesson_service, tymeslot_service, whatsapp_service
from backend.utils.whatsapp_notifier import render_reminder

router = APIRouter(prefix="/api", tags=["api"])


@router.get("/students", response_model=list[StudentSearchResult])
async def search_students(
    request: Request,
    phone: Optional[str] = None,
    student_name: Optional[str] = None,
    parent_name: Optional[str] = None,
    status: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    try:
        verify_webhook_secret(request)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")

    try:
        rows = await whatsapp_service.search_students(
            db,
            phone=phone,
            student_name=student_name,
            parent_name=parent_name,
            status=status,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    return [
        StudentSearchResult(
            student=row["student"],
            parent=row["parent"],
            source=row["source"],
        )
        for row in rows
    ]


@router.get("/lessons")
async def get_upcoming_lessons(
    request: Request,
    window: str = "24h",
    db: AsyncSession = Depends(get_db),
):
    try:
        verify_webhook_secret(request)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")

    try:
        hours = int(window.rstrip("h"))
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid window: {window}")

    rows = await lesson_service.get_upcoming_lessons_window(db, hours=hours)
    return [
        {
            "lesson_id": row["lesson"].id,
            "scheduled_at": row["lesson"].scheduled_at.isoformat(),
            "duration_minutes": row["lesson"].duration_minutes,
            "student": {
                "id": row["student"].id,
                "name": row["student"].name,
                "subject": row["student"].subject,
            },
            "parent": {
                "name": row["parent"].name,
                "phone_e164": row["parent"].phone_e164,
            },
            "whatsapp_message": render_reminder(
                parent_name=row["parent"].name,
                student_name=row["student"].name,
                scheduled_at=row["lesson"].scheduled_at,
                location=row["lesson"].location.value if row["lesson"].location else None,
            ),
        }
        for row in rows
    ]


@router.get("/scheduling-settings")
async def get_scheduling_settings(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    try:
        verify_webhook_secret(request)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")

    settings = await tymeslot_service.get_settings(db)
    await db.commit()
    return {
        "reminder_minutes_before": settings.reminder_minutes_before,
        "booking_confirmation_template": settings.booking_confirmation_template
            or tymeslot_service.DEFAULT_CONFIRMATION_TEMPLATE,
        "reminder_template": settings.reminder_template
            or tymeslot_service.DEFAULT_REMINDER_TEMPLATE,
        "post_trial_template": settings.post_trial_template
            or tymeslot_service.DEFAULT_POST_TRIAL_TEMPLATE,
    }


@router.post("/scheduling-settings")
async def update_scheduling_settings(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    try:
        verify_webhook_secret(request)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")

    body = await request.json()
    allowed = {"reminder_minutes_before", "booking_confirmation_template",
                "reminder_template", "post_trial_template"}
    updates = {k: v for k, v in body.items() if k in allowed}
    settings = await tymeslot_service.update_settings(db, **updates)
    await db.commit()
    return {"status": "ok", "reminder_minutes_before": settings.reminder_minutes_before}


@router.get("/lessons/upcoming")
async def get_lessons_needing_reminder(
    request: Request,
    within_minutes: int = 35,
    db: AsyncSession = Depends(get_db),
):
    """Return scheduled lessons starting within `within_minutes` that haven't had a reminder sent."""
    try:
        verify_webhook_secret(request)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")

    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(minutes=within_minutes)

    result = await db.execute(
        select(Lesson)
        .options(
            selectinload(Lesson.student).selectinload(Student.parent),
        )
        .where(
            and_(
                Lesson.status == LessonStatus.scheduled,
                Lesson.scheduled_at >= now,
                Lesson.scheduled_at <= cutoff,
                Lesson.reminder_sent_at.is_(None),
            )
        )
    )
    lessons = result.scalars().all()

    rows = []
    for lesson in lessons:
        student = lesson.student
        parent = student.parent if student else None
        rows.append({
            "lesson_id": lesson.id,
            "scheduled_at": lesson.scheduled_at.isoformat(),
            "duration_minutes": lesson.duration_minutes,
            "zoom_link": lesson.zoom_link,
            "is_trial": (lesson.extra or {}).get("is_trial", False),
            "student": {
                "id": student.id if student else None,
                "name": student.name if student else None,
            },
            "parent": {
                "name": parent.name if parent else None,
                "phone_e164": parent.phone_e164 if parent else None,
            },
        })
    return rows


@router.post("/lessons/{lesson_id}/reminder-sent")
async def mark_reminder_sent(
    lesson_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Called by n8n after successfully sending a reminder WhatsApp."""
    try:
        verify_webhook_secret(request)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")

    result = await db.execute(select(Lesson).where(Lesson.id == lesson_id))
    lesson = result.scalar_one_or_none()
    if not lesson:
        raise HTTPException(status_code=404, detail="Lesson not found")

    lesson.reminder_sent_at = datetime.now(timezone.utc)
    await db.commit()
    return {"status": "ok"}
