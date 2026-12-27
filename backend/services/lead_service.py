import logging
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from datetime import timezone

from backend.models.lead import Channel, LessonType, Note, NoteKind, NoteSeverity, Parent, PaymentMethod, PaymentType, Source, Student, StudentStatus
from backend.schemas.lead import LeadPayload

_SEVERITY_ORDER = {"urgent": 0, "high": 1, "medium": 2, "low": 3}

logger = logging.getLogger(__name__)


async def _get_or_create_source(db: AsyncSession, slug: str) -> Source:
    result = await db.execute(select(Source).where(Source.slug == slug))
    source = result.scalar_one_or_none()
    if source is None:
        raise ValueError(f"Unknown source slug: '{slug}'. Create it in the Sources UI first.")
    return source


async def _upsert_parent(db: AsyncSession, name: str, phone_e164: str, email: Optional[str]) -> tuple[Parent, bool]:
    result = await db.execute(select(Parent).where(Parent.phone_e164 == phone_e164))
    parent = result.scalar_one_or_none()
    if parent:
        parent.name = name
        if email:
            parent.email = email
        return parent, False
    parent = Parent(name=name, phone_e164=phone_e164, email=email)
    db.add(parent)
    await db.flush()
    return parent, True


async def _upsert_student(
    db: AsyncSession,
    parent: Parent,
    source: Source,
    payload,
) -> tuple[Student, bool]:
    result = await db.execute(
        select(Student).where(
            Student.parent_id == parent.id,
            Student.name == payload.name,
            Student.source_id == source.id,
        )
    )
    student = result.scalar_one_or_none()
    if student:
        student.grade = payload.grade
        student.subject = payload.subject
        student.address = payload.address
        if payload.phone_e164:
            student.phone_e164 = payload.phone_e164
        if payload.notes:
            student.notes = payload.notes
        if payload.lesson_rate is not None:
            student.lesson_rate = payload.lesson_rate
        student.lesson_type = payload.lesson_type
        student.custom_metadata = {**student.custom_metadata, **payload.custom_metadata}
        return student, False

    student = Student(
        parent_id=parent.id,
        source_id=source.id,
        name=payload.name,
        grade=payload.grade,
        subject=payload.subject,
        phone_e164=payload.phone_e164,
        address=payload.address,
        notes=payload.notes,
        lesson_rate=payload.lesson_rate,
        lesson_type=payload.lesson_type,
        status=StudentStatus.new,
        custom_metadata=payload.custom_metadata,
    )
    db.add(student)
    await db.flush()
    return student, True


async def upsert_lead(db: AsyncSession, source_slug: str, lead: LeadPayload) -> dict:
    async with db.begin():
        source = await _get_or_create_source(db, source_slug)
        parent, _ = await _upsert_parent(
            db,
            name=lead.parent.name,
            phone_e164=lead.parent.phone,
            email=lead.parent.email,
        )
        student, created = await _upsert_student(db, parent, source, lead.student)

    logger.info("Lead %s: student_id=%s parent_id=%s", "created" if created else "updated", student.id, parent.id)
    return {
        "status": "created" if created else "updated",
        "student_id": student.id,
        "parent_id": parent.id,
    }


# ── Manual CRUD ──────────────────────────────────────────────────────────────

async def list_sources(db: AsyncSession) -> list[Source]:
    result = await db.execute(select(Source).order_by(Source.name))
    return list(result.scalars().all())


async def create_lead_manual(
    db: AsyncSession,
    source_id: str,
    parent_name: str,
    phone_e164: str,
    parent_email: Optional[str],
    student_name: str,
    grade: str,
    subject: Optional[str],
    student_phone_e164: Optional[str],
    student_email: Optional[str] = None,
    address: Optional[str] = None,
    notes: Optional[str] = None,
    lesson_rate: Optional[float] = None,
    status: StudentStatus = StudentStatus.new,
    channel_id: Optional[str] = None,
    lesson_type: LessonType = LessonType.in_person,
    default_payment_method: Optional[PaymentMethod] = None,
) -> dict:
    async with db.begin():
        src_result = await db.execute(select(Source).where(Source.id == source_id))
        source = src_result.scalar_one_or_none()
        if not source:
            raise ValueError("מקור לא נמצא")

        parent, _ = await _upsert_parent(db, parent_name, phone_e164, parent_email)

        dup = await db.execute(
            select(Student).where(
                Student.parent_id == parent.id,
                Student.name == student_name,
                Student.source_id == source_id,
            )
        )
        if dup.scalar_one_or_none():
            raise ValueError("ליד זה כבר קיים במערכת")

        student = Student(
            parent_id=parent.id,
            source_id=source_id,
            name=student_name,
            grade=grade,
            subject=subject,
            phone_e164=student_phone_e164,
            email=student_email,
            address=address,
            notes=notes,
            lesson_rate=lesson_rate,
            lesson_type=lesson_type,
            status=status,
            channel_id=channel_id or None,
            default_payment_method=default_payment_method,
        )
        db.add(student)
        await db.flush()

    return {"student_id": student.id, "parent_id": parent.id}


async def get_lead(db: AsyncSession, student_id: str) -> Optional[dict]:
    result = await db.execute(
        select(Student, Parent, Source)
        .join(Parent, Student.parent_id == Parent.id)
        .join(Source, Student.source_id == Source.id)
        .where(Student.id == student_id)
        .options(selectinload(Student.channel))
    )
    row = result.first()
    if not row:
        return None
    s, p, src = row
    return {"student": s, "parent": p, "source": src}


async def update_lead(
    db: AsyncSession,
    student_id: str,
    source_id: str,
    parent_name: str,
    phone_e164: str,
    parent_email: Optional[str],
    student_name: str,
    grade: str,
    subject: Optional[str],
    student_phone_e164: Optional[str],
    student_email: Optional[str] = None,
    address: Optional[str] = None,
    notes: Optional[str] = None,
    lesson_rate: Optional[float] = None,
    status: StudentStatus = StudentStatus.new,
    channel_id: Optional[str] = None,
    lesson_type: LessonType = LessonType.in_person,
    default_payment_method: Optional[PaymentMethod] = None,
) -> None:
    async with db.begin():
        s_result = await db.execute(select(Student).where(Student.id == student_id))
        student = s_result.scalar_one_or_none()
        if not student:
            raise ValueError("ליד לא נמצא")

        old_parent_id = student.parent_id
        p_result = await db.execute(select(Parent).where(Parent.id == old_parent_id))
        old_parent = p_result.scalar_one_or_none()

        if old_parent and old_parent.phone_e164 != phone_e164:
            existing_p = await db.execute(select(Parent).where(Parent.phone_e164 == phone_e164))
            existing_parent = existing_p.scalar_one_or_none()
            if existing_parent:
                student.parent_id = existing_parent.id
                existing_parent.name = parent_name
                if parent_email:
                    existing_parent.email = parent_email
                await db.flush()
                count_r = await db.execute(
                    select(func.count()).select_from(Student).where(Student.parent_id == old_parent_id)
                )
                if count_r.scalar() == 0:
                    await db.delete(old_parent)
            else:
                old_parent.phone_e164 = phone_e164
                old_parent.name = parent_name
                old_parent.email = parent_email
        elif old_parent:
            old_parent.name = parent_name
            old_parent.email = parent_email

        student.name = student_name
        student.grade = grade
        student.subject = subject
        student.phone_e164 = student_phone_e164
        student.email = student_email
        student.address = address
        student.notes = notes
        student.lesson_rate = lesson_rate
        student.lesson_type = lesson_type
        student.status = status
        student.source_id = source_id
        student.channel_id = channel_id or None
        student.default_payment_method = default_payment_method


async def delete_lead(db: AsyncSession, student_id: str) -> None:
    async with db.begin():
        s_result = await db.execute(select(Student).where(Student.id == student_id))
        student = s_result.scalar_one_or_none()
        if not student:
            return

        parent_id = student.parent_id
        await db.delete(student)
        await db.flush()

        count_r = await db.execute(
            select(func.count()).select_from(Student).where(Student.parent_id == parent_id)
        )
        if count_r.scalar() == 0:
            p_result = await db.execute(select(Parent).where(Parent.id == parent_id))
            parent = p_result.scalar_one_or_none()
            if parent:
                await db.delete(parent)


# ── Sources admin ─────────────────────────────────────────────────────────────

async def create_source(db: AsyncSession, name: str, slug: str, payment_type: PaymentType = PaymentType.direct) -> Source:
    async with db.begin():
        existing = await db.execute(select(Source).where(Source.slug == slug))
        if existing.scalar_one_or_none():
            raise ValueError(f"כינוי '{slug}' כבר קיים")
        source = Source(name=name, slug=slug, payment_type=payment_type)
        db.add(source)
        await db.flush()
    return source


async def update_source(db: AsyncSession, source_id: str, name: str, slug: str, payment_type: PaymentType = PaymentType.direct) -> None:
    async with db.begin():
        result = await db.execute(select(Source).where(Source.id == source_id))
        source = result.scalar_one_or_none()
        if not source:
            raise ValueError("מקור לא נמצא")
        conflict = await db.execute(
            select(Source).where(Source.slug == slug, Source.id != source_id)
        )
        if conflict.scalar_one_or_none():
            raise ValueError(f"כינוי '{slug}' כבר בשימוש")
        source.name = name
        source.slug = slug
        source.payment_type = payment_type


async def delete_source(db: AsyncSession, source_id: str) -> None:
    async with db.begin():
        count_r = await db.execute(
            select(func.count()).select_from(Student).where(Student.source_id == source_id)
        )
        if count_r.scalar() > 0:
            raise ValueError("לא ניתן למחוק מקור עם לידים פעילים")
        result = await db.execute(select(Source).where(Source.id == source_id))
        source = result.scalar_one_or_none()
        if source:
            await db.delete(source)


# ── Channels admin ────────────────────────────────────────────────────────────

async def list_channels(db: AsyncSession) -> list[Channel]:
    result = await db.execute(select(Channel).order_by(Channel.name))
    return list(result.scalars().all())


async def create_channel(db: AsyncSession, name: str, slug: str) -> Channel:
    async with db.begin():
        existing = await db.execute(select(Channel).where(Channel.slug == slug))
        if existing.scalar_one_or_none():
            raise ValueError(f"כינוי '{slug}' כבר קיים")
        channel = Channel(name=name, slug=slug)
        db.add(channel)
        await db.flush()
    return channel


async def update_channel(db: AsyncSession, channel_id: str, name: str, slug: str) -> None:
    async with db.begin():
        result = await db.execute(select(Channel).where(Channel.id == channel_id))
        channel = result.scalar_one_or_none()
        if not channel:
            raise ValueError("ערוץ לא נמצא")
        conflict = await db.execute(
            select(Channel).where(Channel.slug == slug, Channel.id != channel_id)
        )
        if conflict.scalar_one_or_none():
            raise ValueError(f"כינוי '{slug}' כבר בשימוש")
        channel.name = name
        channel.slug = slug


async def delete_channel(db: AsyncSession, channel_id: str) -> None:
    async with db.begin():
        count_r = await db.execute(
            select(func.count()).select_from(Student).where(Student.channel_id == channel_id)
        )
        if count_r.scalar() > 0:
            raise ValueError("לא ניתן למחוק ערוץ עם לידים פעילים")
        result = await db.execute(select(Channel).where(Channel.id == channel_id))
        channel = result.scalar_one_or_none()
        if channel:
            await db.delete(channel)


# ── Notes / Tasks ─────────────────────────────────────────────────────────────

async def get_student_detail(db: AsyncSession, student_id: str) -> Optional[dict]:
    from backend.services.lesson_service import get_active_schedules_for_student, get_lessons_for_student
    from backend.services.whatsapp_service import get_messages_for_student

    lead = await get_lead(db, student_id)
    if not lead:
        return None

    result = await db.execute(
        select(Note).where(Note.student_id == student_id).order_by(Note.created_at.desc())
    )
    notes = list(result.scalars().all())

    open_tasks = [n for n in notes if n.kind == NoteKind.task and n.resolved_at is None]
    rest = [n for n in notes if not (n.kind == NoteKind.task and n.resolved_at is None)]
    open_tasks.sort(key=lambda n: _SEVERITY_ORDER.get(n.severity.value if n.severity else "low", 3))

    lessons = await get_lessons_for_student(db, student_id)
    schedules = await get_active_schedules_for_student(db, student_id)
    whatsapp_messages = await get_messages_for_student(db, student_id)

    return {**lead, "notes": open_tasks + rest, "lessons": lessons, "schedules": schedules, "whatsapp_messages": whatsapp_messages}


async def add_note(
    db: AsyncSession,
    student_id: str,
    body: str,
    kind: NoteKind,
    severity: Optional[NoteSeverity],
) -> Note:
    async with db.begin():
        note = Note(
            student_id=student_id,
            body=body,
            kind=kind,
            severity=severity if kind == NoteKind.task else None,
        )
        db.add(note)
        await db.flush()
    return note


async def toggle_note_resolved(db: AsyncSession, note_id: str) -> None:
    from datetime import datetime
    async with db.begin():
        result = await db.execute(select(Note).where(Note.id == note_id))
        note = result.scalar_one_or_none()
        if note:
            note.resolved_at = None if note.resolved_at else datetime.now(timezone.utc)


async def delete_note(db: AsyncSession, note_id: str) -> None:
    async with db.begin():
        result = await db.execute(select(Note).where(Note.id == note_id))
        note = result.scalar_one_or_none()
        if note:
            await db.delete(note)
