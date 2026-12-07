# Student Self-Scheduling Feature

Tymeslot fires three event types: `booking.created`, `booking.cancelled`, `booking.rescheduled`.
## Summary

Students book their own lesson slots via a personal link. The tutor sets availability once; Tymeslot handles booking, Google Calendar sync, and fires webhooks into the CRM.

**Tool:** [Tymeslot](https://tymeslot.app) — self-hosted on `174.138.105.11` via Docker at `student-booking.mottomation.com`.

---

## Infrastructure

| Component | Value |
| --- | --- |
| Tymeslot URL | `https://student-booking.mottomation.com` |
| Booking base path | `/maayan/{meeting-type-slug}` |
| Docker dir on VPS | `/opt/tymeslot/` |
| Google OAuth | Connected (Calendar + Meet) |
| Zoom OAuth | Connected (auto-generates meeting links) |

---

## Meeting Types

Four meeting types configured in Tymeslot:

| Slug | Type | Video |
| --- | --- | --- |
| `trial-lesson-online` | Trial — first lesson | Zoom |
| `trial-lesson-in-person` | Trial — first lesson | Physical address |
| `repeated-lesson-online` | Ongoing weekly lesson | Zoom |
| `repeated-lesson-in-person` | Ongoing weekly lesson | Physical address |

---

## Key Decisions

- **Self-hosted** (not cloud) — webhooks are paywalled on the free cloud tier
- **Tymeslot is the source of truth for scheduling** — bookings are managed in Tymeslot's calendar; CRM reflects state read-only via webhooks
- **Blocking existing students**: create a "Busy" event in Tymeslot/Google Calendar for time slots occupied by non-link students
- **No bidirectional control** — CRM does not reschedule/cancel via Tymeslot API (too complex, not needed)

---

## Webhook Integration

### Endpoint

```
POST /webhooks/tymeslot
```


### CRM Actions per Event

| Event | Meeting Type | CRM Action |
| --- | --- | --- |
| `booking.created` | Trial (online/in-person) | Find or create lead by email → set status `trial_lesson` → create `Lesson` record |
| `booking.created` | Repeated (online/in-person) | Find student by email → create `Lesson` record → update next lesson date |
| `booking.cancelled` | Any — single booking | Mark `Lesson.status = canceled` |
| `booking.cancelled` | Series cancellation | Mark `Lesson.status = canceled` + set student `status = inactive` |
| `booking.rescheduled` | Any | Update `Lesson.scheduled_at` |

### Lesson Record Fields (stored in CRM)
Each booking creates one `Lesson` row:
- `student_id` — FK to student
- `tymeslot_booking_id` — Tymeslot's booking ID (idempotency key)
- `meeting_type` — trial_online / trial_inperson / lesson_online / lesson_inperson
- `scheduled_at` — datetime of the lesson
- `zoom_link` — populated for online lessons
- `status` — scheduled / completed / canceled / no_show
- `cancel_initiator` — student / parent / tutor (on cancellation)

---

## Notification System

### Trigger Points

| # | When | Channel | Recipient | Content |
| --- | --- | --- | --- | --- |
| 1 | On `booking.created` | WhatsApp | Student | Booking confirmation + Zoom link (if online) |
| 2 | X minutes before lesson | WhatsApp | Student | Reminder + Zoom link |
| 3 | After trial lesson ends | WhatsApp | Student | Follow-up / invite to continue |

### Architecture

```
Tymeslot webhook → CRM stores Lesson with scheduled_at + zoom_link
                        ↓
              n8n cron (every 5 min)
              queries: GET /api/scheduling-settings
              queries: GET /api/lessons/upcoming?within_minutes=35
                        ↓
              For each lesson not yet reminded:
              sends WhatsApp via Evolution API
```

### Notification Settings (editable from CRM)

Stored in a `NotificationSettings` model, viewable and editable from the CRM settings page.

| Setting | Default | Description |
| --- | --- | --- |
| `reminder_minutes_before` | 30 | How many minutes before lesson to send reminder |
| `booking_confirmation_template` | — | WhatsApp message template for booking confirmation |
| `reminder_template` | — | WhatsApp message template for lesson reminder |
| `post_trial_template` | — | WhatsApp message template after a trial lesson |

Templates support variables: `{student_name}`, `{lesson_date}`, `{lesson_time}`, `{zoom_link}`, `{meeting_type}`.

### n8n Settings API

n8n fetches settings before each run so tutor can adjust without redeploying:

```
GET /api/scheduling-settings
```

Response:
```json
{
  "reminder_minutes_before": 30,
  "booking_confirmation_template": "...",
  "reminder_template": "...",
  "post_trial_template": "..."
}
```

---

## Implementation Checklist

### Phase 1 — Tymeslot Deployment ✅
- [x] Docker container running on VPS at `student-booking.mottomation.com`
- [x] nginx reverse proxy + SSL (Let's Encrypt, expires 2027-03-04)
- [x] Google OAuth connected (Calendar sync + Meet)
- [x] Zoom OAuth connected (auto meeting links)
- [x] 4 meeting types configured
- [x] Username slug set to `maayan`

### Phase 2 — CRM Webhook Endpoint
- [ ] `POST /webhooks/tymeslot` route in FastAPI
- [ ] Handle `booking.created` → create/update lead + Lesson record
- [ ] Handle `booking.cancelled` → update Lesson + optionally student status
- [ ] Handle `booking.rescheduled` → update Lesson datetime
- [ ] Configure webhook URL in Tymeslot dashboard

### Phase 3 — Notification Settings
- [ ] `NotificationSettings` model + migration
- [ ] `GET /api/scheduling-settings` endpoint (for n8n)
- [ ] CRM settings UI page to view/edit templates and reminder timing

### Phase 4 — n8n Notification Workflow
- [ ] `GET /api/lessons/upcoming` endpoint (returns lessons starting within N minutes, not yet reminded)
- [ ] n8n cron workflow: fetch settings → fetch upcoming → send WhatsApp per lesson → mark as reminded
- [ ] Handle booking confirmation message on `booking.created`
- [ ] Handle post-trial follow-up after lesson end time passes