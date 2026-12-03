import logging
from datetime import datetime
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.lead import MessageDirection, Parent, Student, WhatsAppMessage
from backend.schemas.lead import normalize_phone_e164

logger = logging.getLogger(__name__)


async def get_students_by_phone(db: AsyncSession, phone_raw: str) -> list[dict]:
    """Return all {student, parent, source} dicts for a given parent phone."""
    from sqlalchemy.orm import selectinload
    from backend.models.lead import Source

    phone = normalize_phone_e164(phone_raw)
    result = await db.execute(
        select(Student, Parent)
        .join(Parent, Student.parent_id == Parent.id)
        .where(or_(Parent.phone_e164 == phone, Student.phone_e164 == phone))
    )
    rows = result.all()
    if not rows:
        return []

    out = []
    for student, parent in rows:
        src_result = await db.execute(
            select(Source).where(Source.id == student.source_id)
        )
        source = src_result.scalar_one_or_none()
        out.append({"student": student, "parent": parent, "source": source})
    return out


async def search_students(
    db: AsyncSession,
    phone: Optional[str] = None,
    student_name: Optional[str] = None,
    parent_name: Optional[str] = None,
    status: Optional[str] = None,
) -> list[dict]:
    """Generic student search — all params are optional and ANDed."""
    from backend.models.lead import Source, StudentStatus

    query = select(Student, Parent).join(Parent, Student.parent_id == Parent.id)

    if phone:
        normalized = normalize_phone_e164(phone)
        query = query.where(
            or_(Parent.phone_e164 == normalized, Student.phone_e164 == normalized)
        )
    if student_name:
        query = query.where(Student.name.ilike(f"%{student_name}%"))
    if parent_name:
        query = query.where(Parent.name.ilike(f"%{parent_name}%"))
    if status:
        query = query.where(Student.status == StudentStatus(status))

    result = await db.execute(query)
    rows = result.all()

    out = []
    for student, parent in rows:
        src_result = await db.execute(select(Source).where(Source.id == student.source_id))
        source = src_result.scalar_one_or_none()
        out.append({"student": student, "parent": parent, "source": source})
    return out


async def log_message(
    db: AsyncSession,
    student_id: str,
    direction: MessageDirection,
    body: str,
    sent_at: datetime,
    contact_phone: Optional[str] = None,
    whatsapp_message_id: Optional[str] = None,
) -> WhatsAppMessage:
    if contact_phone:
        try:
            contact_phone = normalize_phone_e164(contact_phone)
        except Exception:
            pass  # keep raw value if normalization fails
    """Log a WhatsApp message. Raises ValueError if student_id unknown. Skips duplicates."""
    async with db.begin():
        s_result = await db.execute(select(Student).where(Student.id == student_id))
        student = s_result.scalar_one_or_none()
        if not student:
            raise ValueError("student_id not found")

        if whatsapp_message_id:
            ex_result = await db.execute(
                select(WhatsAppMessage).where(WhatsAppMessage.whatsapp_message_id == whatsapp_message_id)
            )
            existing = ex_result.scalar_one_or_none()
            if existing:
                logger.info("WhatsApp message %s already logged, skipping", whatsapp_message_id)
                return existing

        msg = WhatsAppMessage(
            student_id=student_id,
            parent_id=student.parent_id,
            direction=direction,
            body=body,
            sent_at=sent_at,
            contact_phone=contact_phone,
            whatsapp_message_id=whatsapp_message_id,
        )
        db.add(msg)
        await db.flush()
    return msg


async def get_messages_for_student(db: AsyncSession, student_id: str) -> list[WhatsAppMessage]:
    result = await db.execute(
        select(WhatsAppMessage)
        .where(WhatsAppMessage.student_id == student_id)
        .order_by(WhatsAppMessage.sent_at.asc())
    )
    return list(result.scalars().all())
