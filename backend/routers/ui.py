import secrets
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy.orm import selectinload

from backend.config import settings
from backend.database import get_db
from backend.middleware.auth import create_session_cookie, delete_session_cookie
from backend.models.lead import CancelCharge, CancelInitiator, Channel, Lesson, LessonLocation, LessonStatus, LessonType, NoteKind, NoteSeverity, Parent, PaymentMethod, PaymentStatus, PaymentType, RecurringSchedule, Source, Student, StudentStatus
from backend.services import lesson_service, tymeslot_service, settings_service
from backend.schemas.lead import normalize_phone_e164
from backend.services import lead_service

templates = Jinja2Templates(directory="backend/templates")
router = APIRouter(tags=["ui"])

_ISRAEL_TZ = ZoneInfo("Asia/Jerusalem")

def _to_ist(dt):
    if dt is None:
        return dt
    from datetime import timezone as _tz
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_tz.utc)
    return dt.astimezone(_ISRAEL_TZ)

templates.env.filters["to_ist"] = _to_ist

import time as _time

_pending_count_cache: dict = {"count": 0, "updated_at": 0.0}
templates.env.globals["get_pending_count"] = lambda: _pending_count_cache["count"]

async def _get_pending_count(db: AsyncSession) -> int:
    from sqlalchemy import func as sa_func
    from backend.models.lead import LessonStatus as _LS
    result = await db.execute(
        select(sa_func.count()).select_from(Lesson).where(Lesson.status == _LS.pending_approval)
    )
    count = result.scalar() or 0
    _pending_count_cache["count"] = count
    _pending_count_cache["updated_at"] = _time.monotonic()
    return count


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, error: str = ""):
    return templates.TemplateResponse("login.html", {"request": request, "error": error})


@router.post("/login")
async def login(request: Request, password: str = Form(...)):
    if not settings.app_password or not secrets.compare_digest(password, settings.app_password):
        return templates.TemplateResponse(
            "login.html",
            {"request": request, "error": "סיסמה שגויה"},
            status_code=401,
        )
    response = RedirectResponse(url="/", status_code=303)
    create_session_cookie(response, secure=request.url.scheme == "https")
    return response


@router.post("/logout")
async def logout():
    response = RedirectResponse(url="/login", status_code=303)
    delete_session_cookie(response)
    return response


@router.get("/", response_class=HTMLResponse)
async def leads_list(request: Request, db: AsyncSession = Depends(get_db)):
    statuses = ["new", "contacted", "trial_lesson", "after_trial_lesson", "active", "inactive", "rejected"]
    query = (
        select(Student, Parent, Source)
        .join(Parent)
        .join(Source)
        .options(selectinload(Student.channel))
    ).order_by(Student.created_at.desc())
    result = await db.execute(query)
    rows = result.all()
    today = datetime.utcnow().date()
    leads_by_status: dict[str, list] = {s: [] for s in statuses}
    total = 0
    for student, parent, source in rows:
        created = student.created_at
        created_date = created.date() if hasattr(created, "date") else created
        days_ago = (today - created_date).days
        leads_by_status[student.status.value].append(
            {"student": student, "parent": parent, "source": source, "days_ago": days_ago}
        )
        total += 1
    pending_count = await _get_pending_count(db)
    kbn_vis = await settings_service.get_kbn_vis(db)
    return templates.TemplateResponse(
        "leads.html",
        {
            "request": request,
            "leads_by_status": leads_by_status,
            "statuses": statuses,
            "total_leads": total,
            "pending_count": pending_count,
            "initial_vis": kbn_vis,
        },
    )


@router.post("/settings/kbn-filter", response_class=HTMLResponse)
async def save_kbn_filter(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request.json()
    vis = body.get("vis", [])
    if isinstance(vis, list):
        await settings_service.set_kbn_vis(db, vis)
    return HTMLResponse(status_code=204)


# ── Lead CRUD ─────────────────────────────────────────────────────────────────

@router.get("/leads/new", response_class=HTMLResponse)
async def lead_new_page(request: Request, db: AsyncSession = Depends(get_db)):
    sources = await lead_service.list_sources(db)
    channels = await lead_service.list_channels(db)
    is_htmx = request.headers.get("HX-Request") == "true"
    return templates.TemplateResponse(
        "lead_form_partial.html" if is_htmx else "lead_form.html",
        {"request": request, "sources": sources, "channels": channels,
         "student": None, "parent": None, "action_url": "/leads/new", "error": None},
    )


@router.post("/leads/new")
async def lead_create(
    request: Request,
    source_id: str = Form(...),
    parent_name: str = Form(...),
    parent_phone: str = Form(...),
    parent_email: str = Form(""),
    student_name: str = Form(...),
    grade: str = Form(...),
    subject: str = Form(""),
    student_phone: str = Form(""),
    student_email: str = Form(""),
    address: str = Form(""),
    notes: str = Form(""),
    lesson_rate: str = Form(""),
    status: str = Form("new"),
    channel_id: str = Form(""),
    lesson_type: str = Form("in_person"),
    default_payment_method: str = Form(""),
    db: AsyncSession = Depends(get_db),
):
    try:
        await lead_service.create_lead_manual(
            db,
            source_id=source_id,
            parent_name=parent_name.strip(),
            phone_e164=normalize_phone_e164(parent_phone),
            parent_email=parent_email.strip() or None,
            student_name=student_name.strip(),
            grade=grade.strip(),
            subject=subject.strip() or None,
            student_phone_e164=normalize_phone_e164(student_phone.strip()) if student_phone.strip() else None,
            student_email=student_email.strip() or None,
            address=address.strip() or None,
            notes=notes.strip() or None,
            lesson_rate=float(lesson_rate.strip()) if lesson_rate.strip() else None,
            status=StudentStatus(status),
            channel_id=channel_id.strip() or None,
            lesson_type=LessonType(lesson_type),
            default_payment_method=PaymentMethod(default_payment_method) if default_payment_method.strip() else None,
        )
        return RedirectResponse(url="/", status_code=303)
    except Exception as e:
        sources = await lead_service.list_sources(db)
        channels = await lead_service.list_channels(db)
        return templates.TemplateResponse("lead_form.html", {
            "request": request,
            "sources": sources,
            "channels": channels,
            "student": None,
            "parent": None,
            "action_url": "/leads/new",
            "error": str(e),
        }, status_code=400)


@router.get("/leads/{student_id}/edit", response_class=HTMLResponse)
async def lead_edit_page(request: Request, student_id: str, db: AsyncSession = Depends(get_db)):
    lead = await lead_service.get_lead(db, student_id)
    if not lead:
        return RedirectResponse(url="/", status_code=303)
    sources = await lead_service.list_sources(db)
    channels = await lead_service.list_channels(db)
    is_htmx = request.headers.get("HX-Request") == "true"
    return templates.TemplateResponse(
        "lead_form_partial.html" if is_htmx else "lead_form.html",
        {"request": request, "sources": sources, "channels": channels,
         "student": lead["student"], "parent": lead["parent"],
         "action_url": f"/leads/{student_id}/edit", "error": None},
    )


@router.post("/leads/{student_id}/edit")
async def lead_update(
    request: Request,
    student_id: str,
    source_id: str = Form(...),
    parent_name: str = Form(...),
    parent_phone: str = Form(...),
    parent_email: str = Form(""),
    student_name: str = Form(...),
    grade: str = Form(...),
    subject: str = Form(""),
    student_phone: str = Form(""),
    student_email: str = Form(""),
    address: str = Form(""),
    notes: str = Form(""),
    lesson_rate: str = Form(""),
    status: str = Form("new"),
    channel_id: str = Form(""),
    lesson_type: str = Form("in_person"),
    default_payment_method: str = Form(""),
    db: AsyncSession = Depends(get_db),
):
    try:
        await lead_service.update_lead(
            db,
            student_id=student_id,
            source_id=source_id,
            parent_name=parent_name.strip(),
            phone_e164=normalize_phone_e164(parent_phone),
            parent_email=parent_email.strip() or None,
            student_name=student_name.strip(),
            grade=grade.strip(),
            subject=subject.strip() or None,
            student_phone_e164=normalize_phone_e164(student_phone.strip()) if student_phone.strip() else None,
            student_email=student_email.strip() or None,
            address=address.strip() or None,
            notes=notes.strip() or None,
            lesson_rate=float(lesson_rate.strip()) if lesson_rate.strip() else None,
            status=StudentStatus(status),
            channel_id=channel_id.strip() or None,
            lesson_type=LessonType(lesson_type),
            default_payment_method=PaymentMethod(default_payment_method) if default_payment_method.strip() else None,
        )
        return RedirectResponse(url="/", status_code=303)
    except Exception as e:
        lead = await lead_service.get_lead(db, student_id)
        sources = await lead_service.list_sources(db)
        channels = await lead_service.list_channels(db)
        return templates.TemplateResponse("lead_form.html", {
            "request": request,
            "sources": sources,
            "channels": channels,
            "student": lead["student"] if lead else None,
            "parent": lead["parent"] if lead else None,
            "action_url": f"/leads/{student_id}/edit",
            "error": str(e),
        }, status_code=400)


@router.post("/leads/{student_id}/delete")
async def lead_delete(student_id: str, db: AsyncSession = Depends(get_db)):
    await lead_service.delete_lead(db, student_id)
    return RedirectResponse(url="/", status_code=303)


# ── Sources admin ─────────────────────────────────────────────────────────────

@router.get("/admin/sources", response_class=HTMLResponse)
async def admin_sources_page(request: Request, error: str = "", db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Source, func.count(Student.id).label("student_count"))
        .outerjoin(Student, Student.source_id == Source.id)
        .group_by(Source.id)
        .order_by(Source.name)
    )
    sources = [{"source": src, "student_count": count} for src, count in result.all()]
    return templates.TemplateResponse("admin_sources.html", {
        "request": request,
        "sources": sources,
        "error": error,
    })


@router.post("/admin/sources")
async def admin_source_create(
    name: str = Form(...),
    slug: str = Form(...),
    payment_type: str = Form("direct"),
    db: AsyncSession = Depends(get_db),
):
    try:
        await lead_service.create_source(db, name=name.strip(), slug=slug.strip().lower(), payment_type=PaymentType(payment_type))
    except ValueError as e:
        return RedirectResponse(url=f"/admin/sources?error={e}", status_code=303)
    return RedirectResponse(url="/admin/sources", status_code=303)


@router.post("/admin/sources/{source_id}/edit")
async def admin_source_update(
    source_id: str,
    name: str = Form(...),
    slug: str = Form(...),
    payment_type: str = Form("direct"),
    db: AsyncSession = Depends(get_db),
):
    try:
        await lead_service.update_source(db, source_id=source_id, name=name.strip(), slug=slug.strip().lower(), payment_type=PaymentType(payment_type))
    except ValueError as e:
        return RedirectResponse(url=f"/admin/sources?error={e}", status_code=303)
    return RedirectResponse(url="/admin/sources", status_code=303)


@router.post("/admin/sources/{source_id}/delete")
async def admin_source_delete(source_id: str, db: AsyncSession = Depends(get_db)):
    try:
        await lead_service.delete_source(db, source_id)
    except ValueError as e:
        return RedirectResponse(url=f"/admin/sources?error={e}", status_code=303)
    return RedirectResponse(url="/admin/sources", status_code=303)


# ── Channels admin ─────────────────────────────────────────────────────────────

@router.get("/admin/channels", response_class=HTMLResponse)
async def admin_channels_page(request: Request, error: str = "", db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Channel, func.count(Student.id).label("student_count"))
        .outerjoin(Student, Student.channel_id == Channel.id)
        .group_by(Channel.id)
        .order_by(Channel.name)
    )
    channels = [{"channel": ch, "student_count": count} for ch, count in result.all()]
    return templates.TemplateResponse("admin_channels.html", {
        "request": request,
        "channels": channels,
        "error": error,
    })


@router.post("/admin/channels")
async def admin_channel_create(
    name: str = Form(...),
    slug: str = Form(...),
    db: AsyncSession = Depends(get_db),
):
    try:
        await lead_service.create_channel(db, name=name.strip(), slug=slug.strip().lower())
    except ValueError as e:
        return RedirectResponse(url=f"/admin/channels?error={e}", status_code=303)
    return RedirectResponse(url="/admin/channels", status_code=303)


@router.post("/admin/channels/{channel_id}/edit")
async def admin_channel_update(
    channel_id: str,
    name: str = Form(...),
    slug: str = Form(...),
    db: AsyncSession = Depends(get_db),
):
    try:
        await lead_service.update_channel(db, channel_id=channel_id, name=name.strip(), slug=slug.strip().lower())
    except ValueError as e:
        return RedirectResponse(url=f"/admin/channels?error={e}", status_code=303)
    return RedirectResponse(url="/admin/channels", status_code=303)


@router.post("/admin/channels/{channel_id}/delete")
async def admin_channel_delete(channel_id: str, db: AsyncSession = Depends(get_db)):
    try:
        await lead_service.delete_channel(db, channel_id)
    except ValueError as e:
        return RedirectResponse(url=f"/admin/channels?error={e}", status_code=303)
    return RedirectResponse(url="/admin/channels", status_code=303)


# ── Notification settings ───────────────────────────────────────────────────────

@router.get("/admin/notifications", response_class=HTMLResponse)
async def admin_notifications_page(
    request: Request,
    saved: str = "",
    db: AsyncSession = Depends(get_db),
):
    s = await tymeslot_service.get_settings(db)
    await db.commit()
    return templates.TemplateResponse("admin_notifications.html", {
        "request": request,
        "settings": s,
        "defaults": {
            "booking_confirmation_template": tymeslot_service.DEFAULT_CONFIRMATION_TEMPLATE,
            "reminder_template": tymeslot_service.DEFAULT_REMINDER_TEMPLATE,
            "post_trial_template": tymeslot_service.DEFAULT_POST_TRIAL_TEMPLATE,
        },
        "saved": saved,
    })


@router.post("/admin/notifications")
async def admin_notifications_update(
    reminder_minutes_before: int = Form(30),
    booking_confirmation_template: str = Form(""),
    reminder_template: str = Form(""),
    post_trial_template: str = Form(""),
    db: AsyncSession = Depends(get_db),
):
    await tymeslot_service.update_settings(
        db,
        reminder_minutes_before=reminder_minutes_before,
        booking_confirmation_template=booking_confirmation_template.strip() or None,
        reminder_template=reminder_template.strip() or None,
        post_trial_template=post_trial_template.strip() or None,
    )
    await db.commit()
    return RedirectResponse(url="/admin/notifications?saved=1", status_code=303)


# ── Student detail + notes ────────────────────────────────────────────────────

@router.get("/leads/{student_id}", response_class=HTMLResponse)
async def student_detail(request: Request, student_id: str, db: AsyncSession = Depends(get_db)):
    from datetime import datetime, timedelta
    detail = await lead_service.get_student_detail(db, student_id)
    if not detail:
        return RedirectResponse(url="/", status_code=303)
    now = datetime.now(_ISRAEL_TZ)
    pending_count = await _get_pending_count(db)
    return templates.TemplateResponse("student_detail.html", {
        "request": request,
        **detail,
        "now": now,
        "today": now.date(),
        "tomorrow": (now + timedelta(days=1)).date(),
        "pending_count": pending_count,
    })


@router.post("/leads/{student_id}/notes")
async def note_add(
    student_id: str,
    body: str = Form(...),
    kind: str = Form("note"),
    severity: str = Form(""),
    db: AsyncSession = Depends(get_db),
):
    await lead_service.add_note(
        db,
        student_id=student_id,
        body=body.strip(),
        kind=NoteKind(kind),
        severity=NoteSeverity(severity) if severity else None,
    )
    return RedirectResponse(url=f"/leads/{student_id}", status_code=303)


@router.post("/leads/{student_id}/notes/{note_id}/resolve")
async def note_resolve(student_id: str, note_id: str, db: AsyncSession = Depends(get_db)):
    await lead_service.toggle_note_resolved(db, note_id)
    return RedirectResponse(url=f"/leads/{student_id}", status_code=303)


@router.post("/leads/{student_id}/notes/{note_id}/delete")
async def note_delete(student_id: str, note_id: str, db: AsyncSession = Depends(get_db)):
    await lead_service.delete_note(db, note_id)
    return RedirectResponse(url=f"/leads/{student_id}", status_code=303)


# ── Lessons ────────────────────────────────────────────────────────────────────

_LESSON_TYPE_TO_LOCATION = {
    "online": "online",
    "in_person": "student_place",
    "hybrid": "student_place",
}

@router.get("/lessons/new", response_class=HTMLResponse)
async def lesson_new_form(request: Request, student_id: str, lesson_type: str = "in_person"):
    return templates.TemplateResponse("lesson_form_partial.html", {
        "request": request,
        "lesson": None,
        "student_id": student_id,
        "action_url": "/lessons",
        "default_location": _LESSON_TYPE_TO_LOCATION.get(lesson_type, "student_place"),
    })


@router.post("/lessons")
async def lesson_create(
    student_id: str = Form(...),
    scheduled_date: str = Form(...),
    scheduled_time: str = Form(...),
    duration_minutes: int = Form(60),
    status: str = Form("scheduled"),
    lesson_rate: str = Form(""),
    location: str = Form(""),
    zoom_link: str = Form(""),
    notes: str = Form(""),
    cancel_initiator: str = Form(""),
    cancel_charge: str = Form(""),
    cancel_reason: str = Form(""),
    notify_whatsapp: Optional[str] = Form(None),
    payment_status: str = Form("unpaid"),
    payment_method: str = Form(""),
    db: AsyncSession = Depends(get_db),
):
    from datetime import datetime, timezone as _tz
    from sqlalchemy import select as sa_select
    from backend.models.lead import Parent as ParentModel, Student as StudentModel
    from backend.utils.whatsapp_notifier import send_lesson_confirmation

    scheduled_at = (
        datetime.fromisoformat(f"{scheduled_date}T{scheduled_time}")
        .replace(tzinfo=_ISRAEL_TZ)
        .astimezone(_tz.utc)
        .replace(tzinfo=None)
    )
    should_notify = notify_whatsapp == "1"

    # Pre-fetch parent info before opening the lesson transaction
    parent_phone = parent_name = student_name_val = None
    if should_notify:
        async with db.begin():
            row = (await db.execute(
                sa_select(StudentModel, ParentModel)
                .join(ParentModel, StudentModel.parent_id == ParentModel.id)
                .where(StudentModel.id == student_id)
            )).first()
            if row:
                parent_phone = row[1].phone_e164
                parent_name = row[1].name
                student_name_val = row[0].name

    await lesson_service.create_lesson(
        db,
        student_id=student_id,
        scheduled_at=scheduled_at,
        duration_minutes=duration_minutes,
        status=LessonStatus(status),
        lesson_rate=float(lesson_rate.strip()) if lesson_rate.strip() else None,
        location=LessonLocation(location) if location.strip() else None,
        zoom_link=zoom_link.strip() or None,
        notes=notes,
        cancel_initiator=CancelInitiator(cancel_initiator) if cancel_initiator.strip() else None,
        cancel_charge=CancelCharge(cancel_charge) if cancel_charge.strip() else None,
        cancel_reason=cancel_reason,
        notify_whatsapp=should_notify,
        payment_status=PaymentStatus(payment_status) if payment_status.strip() else PaymentStatus.unpaid,
        payment_method=PaymentMethod(payment_method) if payment_method.strip() else None,
    )

    if should_notify and parent_phone:
        await send_lesson_confirmation(
            parent_phone=parent_phone,
            parent_name=parent_name,
            student_name=student_name_val,
            scheduled_at=scheduled_at,
            location=location.strip() or None,
        )

    return RedirectResponse(url=f"/leads/{student_id}", status_code=303)


@router.get("/lessons/{lesson_id}/edit", response_class=HTMLResponse)
async def lesson_edit_form(request: Request, lesson_id: str, db: AsyncSession = Depends(get_db)):
    from sqlalchemy import select
    result = await db.execute(select(Lesson).where(Lesson.id == lesson_id))
    lesson = result.scalar_one_or_none()
    if not lesson:
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse("lesson_form_partial.html", {
        "request": request,
        "lesson": lesson,
        "student_id": lesson.student_id,
        "action_url": f"/lessons/{lesson_id}",
        "default_location": lesson.location.value if lesson.location else "",
    })


@router.post("/lessons/{lesson_id}")
async def lesson_update(
    request: Request,
    lesson_id: str,
    student_id: str = Form(...),
    scheduled_date: str = Form(...),
    scheduled_time: str = Form(...),
    duration_minutes: int = Form(60),
    status: str = Form("scheduled"),
    lesson_rate: str = Form(""),
    location: str = Form(""),
    zoom_link: str = Form(""),
    notes: str = Form(""),
    cancel_initiator: str = Form(""),
    cancel_charge: str = Form(""),
    cancel_reason: str = Form(""),
    notify_whatsapp: Optional[str] = Form(None),
    payment_status: str = Form("unpaid"),
    payment_method: str = Form(""),
    db: AsyncSession = Depends(get_db),
):
    from datetime import datetime, timezone as _tz
    scheduled_at = (
        datetime.fromisoformat(f"{scheduled_date}T{scheduled_time}")
        .replace(tzinfo=_ISRAEL_TZ)
        .astimezone(_tz.utc)
        .replace(tzinfo=None)
    )
    await lesson_service.update_lesson(
        db,
        lesson_id=lesson_id,
        scheduled_at=scheduled_at,
        duration_minutes=duration_minutes,
        status=LessonStatus(status),
        lesson_rate=float(lesson_rate.strip()) if lesson_rate.strip() else None,
        location=LessonLocation(location) if location.strip() else None,
        zoom_link=zoom_link.strip() or None,
        notes=notes,
        cancel_initiator=CancelInitiator(cancel_initiator) if cancel_initiator.strip() else None,
        cancel_charge=CancelCharge(cancel_charge) if cancel_charge.strip() else None,
        cancel_reason=cancel_reason,
        notify_whatsapp=notify_whatsapp == "1",
        payment_status=PaymentStatus(payment_status) if payment_status.strip() else PaymentStatus.unpaid,
        payment_method=PaymentMethod(payment_method) if payment_method.strip() else None,
    )
    redirect_to = request.headers.get("referer") or f"/leads/{student_id}"
    return RedirectResponse(url=redirect_to, status_code=303)


@router.post("/lessons/{lesson_id}/delete")
async def lesson_delete(lesson_id: str, db: AsyncSession = Depends(get_db)):
    student_id = await lesson_service.delete_lesson(db, lesson_id)
    return RedirectResponse(url=f"/leads/{student_id}", status_code=303)


@router.post("/lessons/{lesson_id}/approve")
async def lesson_approve(lesson_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    from fastapi.responses import Response
    lesson = await lesson_service.approve_lesson(db, lesson_id)
    if request.headers.get("HX-Request"):
        # Return empty — HTMX will delete the target element (hx-swap="delete")
        return Response(status_code=200, content="")
    # From student detail: go back to student page
    referer = request.headers.get("referer", f"/leads/{lesson.student_id}")
    return RedirectResponse(url=referer, status_code=303)


@router.post("/students/{student_id}/lessons/bulk-payment")
async def lessons_bulk_payment(
    student_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    from fastapi.responses import JSONResponse
    body = await request.json()
    lesson_ids = body.get("lesson_ids") or []
    method_str = body.get("payment_method") or ""
    method = PaymentMethod(method_str) if method_str.strip() else None
    updated = await lesson_service.bulk_mark_paid(db, lesson_ids, method)
    return JSONResponse({"updated": updated})


@router.post("/approvals/approve-selected")
async def approvals_approve_selected(
    lesson_ids: list[str] = Form(default=[]),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import update
    from backend.models.lead import LessonStatus as _LS
    if lesson_ids:
        async with db.begin():
            await db.execute(
                update(Lesson)
                .where(Lesson.id.in_(lesson_ids))
                .where(Lesson.status == _LS.pending_approval)
                .values(status=_LS.completed)
            )
    return RedirectResponse(url="/approvals", status_code=303)


@router.post("/approvals/approve-all")
async def approvals_approve_all(db: AsyncSession = Depends(get_db)):
    from sqlalchemy import update
    from backend.models.lead import LessonStatus as _LS
    async with db.begin():
        await db.execute(
            update(Lesson)
            .where(Lesson.status == _LS.pending_approval)
            .values(status=_LS.completed)
        )
    return RedirectResponse(url="/approvals", status_code=303)


@router.get("/approvals", response_class=HTMLResponse)
async def approvals_page(request: Request, db: AsyncSession = Depends(get_db)):
    from datetime import datetime
    pending = await lesson_service.get_pending_approval_lessons(db)
    now = datetime.now(_ISRAEL_TZ)
    return templates.TemplateResponse("approvals_page.html", {
        "request": request,
        "pending": pending,
        "now": now,
        "pending_count": len(pending),
    })


# ── Schedule page ──────────────────────────────────────────────────────────────

import hashlib

_WEEKDAY_LABELS = ["ראשון", "שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת"]
_MONTH_NAMES_HE = ["ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
                   "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר"]
def _israeli_weekday(d) -> int:
    """Convert Python weekday (Mon=0) to Israeli (Sun=0)."""
    return (d.weekday() + 1) % 7


def _student_color(student_id: str) -> str:
    digest = hashlib.md5(student_id.encode()).hexdigest()
    hue = int(digest[:8], 16) % 360
    return f"hsl({hue}, 70%, 40%)"


@router.get("/schedule", response_class=HTMLResponse)
async def schedule_page(request: Request, month: str = "", db: AsyncSession = Depends(get_db)):
    import calendar as _cal
    from datetime import datetime, timedelta, date as _date
    from collections import defaultdict

    from datetime import timezone as _tz
    today = datetime.now(_ISRAEL_TZ).date()

    # Parse or default to current month
    try:
        year, m = (int(x) for x in month.split("-")) if month else (None, None)
        if not year:
            raise ValueError
    except ValueError:
        year, m = today.year, today.month

    # Clamp to max 3 months ahead
    max_total = today.month + 3
    max_y = today.year + (max_total - 1) // 12
    max_m = (max_total - 1) % 12 + 1
    if (year > max_y) or (year == max_y and m > max_m):
        year, m = max_y, max_m

    current_month = f"{year}-{m:02d}"
    prev_year, prev_m = (year - 1, 12) if m == 1 else (year, m - 1)
    next_year, next_m = (year + 1, 1) if m == 12 else (year, m + 1)
    at_max = (year == max_y and m >= max_m)

    # Compute grid bounds: Sunday before month start → Saturday after month end
    first_day = _date(year, m, 1)
    _, last_day_num = _cal.monthrange(year, m)
    last_day = _date(year, m, last_day_num)
    grid_start = first_day - timedelta(days=_israeli_weekday(first_day))
    grid_end = last_day + timedelta(days=(6 - _israeli_weekday(last_day)) % 7)

    rows = await lesson_service.get_lessons_in_date_range(db, grid_start, grid_end)

    grouped: dict = defaultdict(list)
    for row in rows:
        from datetime import timezone as _tz
        sa = row["lesson"].scheduled_at
        if sa.tzinfo is None:
            sa = sa.replace(tzinfo=_tz.utc)
        grouped[sa.astimezone(_ISRAEL_TZ).date()].append(row)

    student_colors: dict[str, str] = {}
    for row in rows:
        sid = row["student"].id
        if sid not in student_colors:
            student_colors[sid] = _student_color(sid)

    grouped_lessons = [
        (d, grouped[d], f"יום {_WEEKDAY_LABELS[_israeli_weekday(d)]}, {d.strftime('%d/%m/%Y')}")
        for d in sorted(grouped.keys())
    ]

    grid_weeks = []
    ptr = grid_start
    while ptr <= grid_end:
        week = []
        for i in range(7):
            d = ptr + timedelta(days=i)
            week.append({
                "date": d,
                "date_str": d.strftime("%d/%m"),
                "weekday_name": _WEEKDAY_LABELS[i],
                "lessons": grouped.get(d, []),
                "is_today": d == today,
                "is_past": d < today,
                "in_month": d.month == m,
            })
        grid_weeks.append(week)
        ptr += timedelta(weeks=1)

    return templates.TemplateResponse("schedule_page.html", {
        "request": request,
        "grouped_lessons": grouped_lessons,
        "grid_weeks": grid_weeks,
        "student_colors": student_colors,
        "month_name": _MONTH_NAMES_HE[m - 1],
        "year": year,
        "current_month": current_month,
        "prev_month": f"{prev_year}-{prev_m:02d}",
        "next_month": f"{next_year}-{next_m:02d}",
        "at_max": at_max,
    })


# ── Payments ──────────────────────────────────────────────────────────────────

@router.get("/payments", response_class=HTMLResponse)
async def payments_dashboard(request: Request, db: AsyncSession = Depends(get_db)):
    from backend.services import payments_service
    data = await payments_service.get_payments_dashboard(db)
    await db.commit()
    return templates.TemplateResponse("payments.html", {"request": request, **data})


@router.get("/payments/{student_id}", response_class=HTMLResponse)
async def student_payments_page(request: Request, student_id: str, db: AsyncSession = Depends(get_db)):
    from backend.services import payments_service
    data = await payments_service.get_student_payments(db, student_id)
    if not data:
        return RedirectResponse(url="/payments", status_code=303)
    await db.commit()
    return templates.TemplateResponse("student_payments.html", {"request": request, **data})


@router.post("/students/{student_id}/default-payment-method")
async def set_default_payment_method(
    student_id: str,
    method: str = Form(""),
    db: AsyncSession = Depends(get_db),
):
    from backend.services import payments_service
    m = PaymentMethod(method) if method.strip() else None
    await payments_service.set_default_payment_method(db, student_id, m)
    await db.commit()
    return RedirectResponse(url=f"/payments/{student_id}", status_code=303)


# ── Billing page ───────────────────────────────────────────────────────────────

@router.get("/billing", response_class=HTMLResponse)
async def billing_page(request: Request, month: str = "", db: AsyncSession = Depends(get_db)):
    from datetime import datetime

    try:
        year, m = (int(x) for x in month.split("-")) if month else (None, None)
        if not year:
            raise ValueError
    except ValueError:
        now = datetime.now(_ISRAEL_TZ)
        year, m = now.year, now.month

    billing_rows = await lesson_service.get_billing_for_month(db, year, m)
    grand_total = sum(r["total"] for r in billing_rows)

    prev_year, prev_m = (year - 1, 12) if m == 1 else (year, m - 1)
    next_year, next_m = (year + 1, 1) if m == 12 else (year, m + 1)

    return templates.TemplateResponse("billing_page.html", {
        "request": request,
        "billing_rows": billing_rows,
        "grand_total": grand_total,
        "year": year,
        "month": m,
        "month_name": _MONTH_NAMES_HE[m - 1],
        "prev_month": f"{prev_year}-{prev_m:02d}",
        "next_month": f"{next_year}-{next_m:02d}",
        "current_month": f"{year}-{m:02d}",
    })


# ── Recurring Schedules ────────────────────────────────────────────────────────

@router.get("/schedules/new", response_class=HTMLResponse)
async def schedule_new_form(request: Request, student_id: str):
    return templates.TemplateResponse("schedule_form_partial.html", {
        "request": request,
        "schedule": None,
        "student_id": student_id,
        "action_url": "/schedules",
    })


@router.post("/schedules")
async def schedule_create(
    student_id: str = Form(...),
    weekday: int = Form(...),
    lesson_time: str = Form(...),
    duration_minutes: int = Form(60),
    lesson_rate: str = Form(""),
    starts_on: str = Form(...),
    db: AsyncSession = Depends(get_db),
):
    from datetime import date as date_type
    starts = date_type.fromisoformat(starts_on)
    await lesson_service.create_schedule(
        db,
        student_id=student_id,
        weekday=weekday,
        lesson_time=lesson_time,
        duration_minutes=duration_minutes,
        lesson_rate=float(lesson_rate.strip()) if lesson_rate.strip() else None,
        starts_on=starts,
    )
    return RedirectResponse(url=f"/leads/{student_id}", status_code=303)


@router.get("/schedules/{schedule_id}/edit", response_class=HTMLResponse)
async def schedule_edit_form(request: Request, schedule_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(RecurringSchedule).where(RecurringSchedule.id == schedule_id))
    schedule = result.scalar_one_or_none()
    if not schedule:
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse("schedule_form_partial.html", {
        "request": request,
        "schedule": schedule,
        "student_id": schedule.student_id,
        "action_url": f"/schedules/{schedule_id}",
    })


@router.post("/schedules/{schedule_id}")
async def schedule_update(
    schedule_id: str,
    student_id: str = Form(...),
    weekday: int = Form(...),
    lesson_time: str = Form(...),
    duration_minutes: int = Form(60),
    lesson_rate: str = Form(""),
    starts_on: str = Form(""),
    db: AsyncSession = Depends(get_db),
):
    from datetime import date as date_type
    starts = date_type.fromisoformat(starts_on) if starts_on else None
    await lesson_service.update_schedule(
        db,
        schedule_id=schedule_id,
        weekday=weekday,
        lesson_time=lesson_time,
        duration_minutes=duration_minutes,
        lesson_rate=float(lesson_rate.strip()) if lesson_rate.strip() else None,
        starts_on=starts,
    )
    return RedirectResponse(url=f"/leads/{student_id}", status_code=303)


@router.post("/schedules/{schedule_id}/delete")
async def schedule_delete(schedule_id: str, db: AsyncSession = Depends(get_db)):
    student_id = await lesson_service.delete_schedule(db, schedule_id)
    return RedirectResponse(url=f"/leads/{student_id}", status_code=303)
