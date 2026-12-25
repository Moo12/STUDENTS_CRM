# Student Scheduling & Lesson Sync
Two independent paths bring lessons into the CRM: student self-booking via Tymeslot, and tutor-created meetings via Google Calendar.

---

## Infrastructure

| Component | Value |
| --- | --- |
| Tymeslot URL | `https://student-booking.mottomation.com` |
| Booking base path | `/maayan/{meeting-type-slug}` |
| Docker dir on VPS | `/opt/tymeslot/` |
| Google OAuth | Connected (Calendar + Meet) |
| Zoom OAuth | Connected (auto-generates meeting links) |
| CRM (VPS) | `https://crm.mottomation.com` |
| n8n (VPS) | `https://welder.mottomation.com` |

---

## Path A — Student Self-Booking (Tymeslot)

Students book their own lesson slots via a personal link. Tymeslot handles booking, Google Calendar sync, and fires webhooks into the CRM.

### Meeting Types

| Slug | Type | Video |
| --- | --- | --- |
| `trial-lesson-online` | Trial — first lesson | Zoom |
| `trial-lesson-in-person` | Trial — first lesson | Physical address |
| `repeated-lesson-online` | Ongoing weekly lesson | Zoom |
| `repeated-lesson-in-person` | Ongoing weekly lesson | Physical address |

### Webhook Endpoint

```
POST /api/webhooks/tymeslot
Header: x-tymeslot-token: <TYMESLOT_WEBHOOK_SECRET>
```
Secret stored in `.env` as `TYMESLOT_WEBHOOK_SECRET`.

### CRM Actions per Event
| Event | Meeting Type | CRM Action |
| --- | --- | --- |
| `booking.created` / `meeting.created` | Trial | Find or create lead by phone → status `trial_lesson` → create `Lesson` |
| `booking.created` / `meeting.created` | Repeated | Find student by phone → create `Lesson` |
| `meeting.series_created` | Recurring | Same as repeated, marks series |
| `booking.cancelled` / `meeting.cancelled` | Single | Mark `Lesson.status = canceled` |
| `meeting.series_cancelled` | Series | Mark lessons canceled + student `status = inactive` |
| `booking.rescheduled` / `meeting.rescheduled` | Any | Update `Lesson.scheduled_at` |

**Phone extraction**: Tymeslot webhook payload may not include phone for dashboard-created meetings. The CRM extracts phone from the meeting description/notes via regex (`0[5]X-XXX-XXXX` or `+972…`).


### n8n Booking Notification

```
Tymeslot webhook → n8n (booking notification flow)
                        ↓
              Build WhatsApp message
              (lesson type: קבוע / חד פעמי | online / in-person)
                        ↓
              Evolution API → student WhatsApp
```

---

## Path B — Tutor Dashboard Meetings (Google Apps Script)

When the tutor creates a lesson directly in Google Calendar, a Google Apps Script syncs it to the CRM. This covers create, reschedule, and cancellation for tutor-created events that Tymeslot has no knowledge of.

### How it works

The Apps Script (`google_calender_event_trigger.gs`) runs on a **calendar change trigger** (`onCalendarChange`). It polls events updated in the last 5 minutes and sends those matching the title prefix to the CRM.

### Tymeslot-Managed vs Tutor-Created Events

Tymeslot sets `extendedProperties.private.createdBy = "tymeslot"` on every GCal event it creates. The Apps Script uses this to distinguish sources:

- **`createdBy === 'tymeslot'`** (student booked via link): GAS stores the event locally for reschedule/cancel tracking but **skips the CRM booking call** — Tymeslot's own `meeting.created` webhook creates the lesson.
- **No ****`createdBy`** (tutor-created): GAS sends the booking to CRM as usual.

Reschedule and cancellation events are always forwarded to CRM regardless of source, as a backup for tutor-initiated changes from Google Calendar.

### Event Convention (Tutor-Created Meetings)

| Field | Convention |
| --- | --- |
| **Title** | Must start with `שיעור` — e.g. `שיעור - דן כהן` |
| **Description** | Must contain an Israeli phone number — e.g. `0522574817` |
| **Description keywords** | `קבוע` → `lesson_type = recurring`; default = `single` |
| **Location / Meet link** | Zoom/Meet URL, `'Video call'` placeholder, or title containing `online` → `location = online` |

Events whose title does not start with `שיעור` are ignored. Tutor-created bookings without a phone or attendee email are skipped.

### Online Detection

The script detects online meetings from multiple signals (in priority order):
1. `conferenceData.entryPoints` has a video URI (Google Meet)
2. `location` starts with `http` (Zoom URL pasted as location)
3. `location` contains `zoom` or `meet.google`
4. `location === 'Video call'` — Google Calendar placeholder when a conference is pending
5. Title contains `online` — Tymeslot naming convention (`שיעור online with …`)
6. Description contains `zoom.us` or `meet.google`

### Webhook Endpoint

```
POST /api/webhooks/gcal
Header: x-gcal-secret: <GCAL_WEBHOOK_SECRET>
```

Secret stored in `.env` as `GCAL_WEBHOOK_SECRET` and in Apps Script via **Project Settings → Script Properties** (key: `GCAL_WEBHOOK_SECRET`).

### Payload Schema (`GcalWebhookPayload`)

| Field | Type | Notes |
| --- | --- | --- |
| `event_type` | `booking` / `reschedule` / `cancellation` | Required |
| `gcal_event_id` | string | Google Calendar event ID (idempotency key) |
| `tymeslot_uid` | string | iCalUID stripped of `@google.com` (future use) |
| `phone` | string | Israeli phone, normalized E.164 in CRM |
| `attendee_email` | string | First non-organizer attendee email |
| `student_name` | string | Extracted from title: `שיעור X - <name>` or `שיעור X with <name>` |
| `start_time` | ISO string | UTC |
| `old_start_time` | ISO string | Previous time, sent on reschedule |
| `duration` | int (minutes) | Calculated from event end-start |
| `lesson_type` | `single` / `recurring` | From `קבוע` keyword |
| `location` | `online` / `in_person` | Detected from conference data, location field, or title |
| `zoom_url` | string | From conferenceData entry point |

### CRM Actions per Event Type

| `event_type` | CRM Action |
| --- | --- |
| `booking` | Find or create student by phone or email → create `Lesson` (idempotent by `gcal_event_id`); student name saved in `Lesson.notes` |
| `reschedule` | Find lesson by `gcal_event_id` → update `scheduled_at`; falls back to student+time lookup |
| `cancellation` | Find lesson by `gcal_event_id` → set `status = canceled`; falls back to student+time lookup |

### Student Lookup (no phone)

If no phone is in the event description but an attendee email exists:
1. Look up existing student by email (checks both `Student.email` and `Parent.email`, case-insensitive)
2. If not found, create a new student with `gcal:{email}` as placeholder `phone_e164` — the tutor can update the real phone later from the CRM

### Apps Script Setup

**Email fallback**: If no phone is present, the CRM tries to find an existing parent by attendee email.
1. Open [script.google.com](https://script.google.com) and paste `google_calender_event_trigger.gs`
2. Go to **Project Settings → Script Properties** → add `GCAL_WEBHOOK_SECRET`
3. Run `initStore()` once to pre-load existing future events (prevents them being treated as new on first trigger run)
4. Add a **Calendar change trigger** pointing to `onCalendarChange`

---

## Deduplication

The two paths could both fire for the same meeting in some edge cases (e.g. the tutor reschedules a Tymeslot-booked event from the calendar). Dedup layers:

| Layer | Mechanism |
| --- | --- |
| **Source separation** | GAS skips new bookings when `extendedProperties.private.createdBy === 'tymeslot'` — Tymeslot handles creation |
| **By booking ID** | Tymeslot handler: skip if `tymeslot_booking_id` already exists. GCal handler: skip if `gcal_event_id` already exists |
| **Fallback by student + time** | Reschedule/cancel handlers fall back to phone+time lookup (±30 min) when the booking ID doesn't match |

---

## Lesson Record Fields

| Field | Description |
| --- | --- |
| `student_id` | FK to student |
| `tymeslot_booking_id` | Tymeslot booking UID or Google Calendar event ID (idempotency key) |
| `scheduled_at` | Datetime of the lesson |
| `duration_minutes` | Lesson length |
| `zoom_link` | Populated for online lessons |
| `notes` | Student name as provided by the booking source |
| `status` | `scheduled` / `completed` / `canceled` / `no_show` |
| `location` | `online` / `student_place` |
| `extra` | JSON — includes `source` (`tymeslot` or `gcal`) and `lesson_type` |

---

## Notification System

### Trigger Points

| # | When | Channel | Recipient | Content |
| --- | --- | --- | --- | --- |
| 1 | On `booking.created` (Tymeslot) | WhatsApp | Student | Booking confirmation + Zoom link (if online) |
| 2 | X minutes before lesson | WhatsApp | Student | Reminder + Zoom link |
| 3 | After trial lesson ends | WhatsApp | Student | Follow-up / invite to continue |

### n8n Reminder Architecture

```
n8n cron (every 5 min)
  → GET /api/scheduling-settings
  → GET /api/lessons/upcoming?within_minutes=35
  → For each lesson not yet reminded:
      send WhatsApp via Evolution API
```

### Notification Settings

Stored in `NotificationSettings` model, editable from CRM settings page.

| Setting | Default | Description |
| --- | --- | --- |
| `reminder_minutes_before` | 30 | Minutes before lesson to send reminder |
| `booking_confirmation_template` | — | Template for booking confirmation |
| `reminder_template` | — | Template for lesson reminder |
| `post_trial_template` | — | Template after trial lesson |

Templates support: `{student_name}`, `{lesson_date}`, `{lesson_time}`, `{zoom_link}`, `{meeting_type}`.

---

## Key Decisions

- **Self-hosted Tymeslot** — webhooks are paywalled on the free cloud tier
- **GAS only for tutor-created events** — Tymeslot sets `extendedProperties.private.createdBy = "tymeslot"` on its GCal events; GAS uses this to skip those bookings and let Tymeslot's webhook handle them
- **Email-only students** — when a GCal booking has an attendee email but no phone, the CRM creates the student with `gcal:{email}` as placeholder phone so the NOT NULL constraint is satisfied; tutor updates the real phone later
- **CRM is append-only for lessons** — no bidirectional control; CRM reflects scheduling state via webhooks

---

## Implementation Status

### Path A — Tymeslot ✅
- [x] Docker container running at `student-booking.mottomation.com`
- [x] nginx reverse proxy + SSL
- [x] Google OAuth + Zoom OAuth connected
- [x] 4 meeting types configured
- [x] `POST /api/webhooks/tymeslot` — handles booking, cancel, reschedule, series
- [x] Phone extraction from meeting description/notes
- [x] Email fallback when no phone in payload
- [x] Title filter for dashboard `meeting.created` events
- [x] n8n booking notification → WhatsApp via Evolution API

### Path B — Google Apps Script ✅
- [x] `POST /api/webhooks/gcal` endpoint with `x-gcal-secret` auth
- [x] `GcalWebhookPayload` schema with `event_type`, `attendee_email`, `tymeslot_uid`
- [x] Booking handler (create lesson, idempotent by `gcal_event_id`; student name in `notes`)
- [x] Reschedule handler (update `scheduled_at`, fallback lookup by student+time)
- [x] Cancellation handler (set `status=canceled`, fallback lookup by student+time)
- [x] Email-only student creation (`gcal:{email}` placeholder phone)
- [x] Case-insensitive email lookup (student and parent)
- [x] Source-based dedup: GAS skips Tymeslot-managed bookings via `createdBy` flag
- [x] Online detection: conference data, location URL, `'Video call'` placeholder, title keyword
- [x] Apps Script (`google_calender_event_trigger.gs`) — title filter, `createdBy` check, phone regex, PropertiesService secret

### Notifications — Partial
- [x] Booking confirmation WhatsApp (Tymeslot path only)
- [ ] `NotificationSettings` model + migration
- [ ] `GET /api/scheduling-settings` endpoint
- [ ] CRM settings UI for templates
- [ ] `GET /api/lessons/upcoming` endpoint
- [ ] n8n reminder cron workflow
- [ ] Post-trial follow-up workflow
