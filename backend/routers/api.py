from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.middleware.auth import verify_webhook_secret
from backend.schemas.api import StudentSearchResult
from backend.services import lesson_service, whatsapp_service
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
