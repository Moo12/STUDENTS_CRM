# Payment Tracking

## Overview

Track lesson payments for direct-pay students. Agency students (source.payment_type == agency)
are excluded — their payment flows through the agency, not the parent.

---

## Data Model

### Student.default_payment_method (new)
Preferred payment method per student. Pre-fills the method selector in the payment UI.
Stored as an optional enum on the Student model.

### Lesson.payment_status (new)
- `unpaid` — default for all completed lessons
- `paid` — payment received
- `waived` — no charge (makeup, free lesson, etc.)

### Lesson.payment_method (new)
Which method was used when marking paid. Nullable — only set when paid/waived.
Values: `bit` · `paybox` · `cash` · `bank_transfer` · `other`

---

## Pages

### `/payments` — Financial Dashboard

**Top summary bar**
- Total unpaid (all time)
- Unpaid this month (₪)
- Collected this month (₪)
- Number of students with any unpaid debt
- Per-method breakdown: "ביט ₪1,200 · מזומן ₪800 · מזומן ₪400" (paid this month)

**Filters**
- Month picker (defaults to current month view, but shows all unpaid regardless)
- Payment method filter
- "Only this month" toggle

**Student table** — one row per direct-pay student with ≥1 unpaid completed lesson
- Student name (link to `/payments/<student_id>`)
- Unpaid lesson count
- Total amount owed (₪)
- Oldest unpaid lesson date (indicates how overdue)
- Default payment method pill
- "פרטים" button → `/payments/<student_id>`

Sorted by oldest unpaid lesson first (most overdue at top).

---

### `/payments/<student_id>` — Per-Student Payment Detail

**Header**
- Student name + grade + subject
- Link back to student lead page (`/leads/<student_id>`)
- Default payment method selector (inline editable, saves via HTMX)
- Summary: total unpaid · total paid all time

**Lesson table** — all completed lessons for this student
- Date · Duration · Rate · Payment status pill · Method used · Mark paid/waived button
- Monthly subtotal rows between groups (e.g. "דצמבר 2026 — 4 שיעורים · ₪800 · 2 שולמו · 2 לא שולמו")

**Filters**
- Status: all / unpaid / paid / waived
- Month picker

**Bulk action bar** (shown when unpaid lessons are visible)
- "בחר כל לא שולמו" → selects all visible unpaid lessons
- Payment method dropdown (defaults to student's default_payment_method)
- "סמן שולם" button → marks selected lessons paid

---

## Routing

| Route | Handler | Description |
| --- | --- | --- |
| GET /payments | payments_dashboard | Full dashboard with summary + student table |
| GET /payments/{student_id} | student_payments | Per-student lesson payment detail |
| POST /students/{student_id}/lessons/bulk-payment | lessons_bulk_payment | Mark selected lessons paid (JSON API) |
| POST /students/{student_id}/default-payment-method | set_default_payment_method | Update student's default method (HTMX) |

---

## Implementation Checklist

- [ ] Add `default_payment_method` to Student model
- [ ] Alembic migration: add payment_status, payment_method to lessons + default_payment_method to students
- [ ] Update lesson_service: create_lesson / update_lesson accept payment params
- [ ] Add bulk_mark_paid to lesson_service
- [ ] Add payments_service with dashboard query + per-student query
- [ ] Add payment routes to ui.py
- [ ] Templates: payments.html, student_payments.html
- [ ] Add "תשלומים" link in student detail card header
- [ ] Wire default_payment_method into student add/edit forms
