from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.middleware.auth import verify_webhook_secret
from backend.schemas.api import StudentSearchResult
from backend.services import whatsapp_service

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
