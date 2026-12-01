# WhatsApp Message Logging

Log inbound and outbound WhatsApp messages from parents/students directly onto the student's timeline in the CRM.

**Status:** planned — not yet implemented.

---

## Problem

WhatsApp is the primary communication channel with parents. Today these conversations exist only in the phone app — there's no history in the CRM, no way to see what was discussed before a lesson, and no audit trail if something is disputed.

---

## Architecture

```
Parent/Student
    ↓ WhatsApp message
Evolution API (WhatsApp bridge)
    ↓ webhook (all messages)
n8n
    ↓ 1. GET /api/students?phone={sender_phone}   [CRM lookup]
    ↓ 2a. Found → POST /api/webhooks/whatsapp      [log message]
    ↓ 2b. Not found → (optional) auto-reply / ignore
CRM
    ↓ stores message on student timeline
Student detail page shows WhatsApp messages in timeline
```

**Why n8n does the lookup instead of the CRM receiving everything:**
- n8n has full context before deciding what to do (log, auto-reply, alert, etc.)
- Unknown numbers can be handled differently (future: lead-capture flow)
- Logic is visible and editable in the n8n UI without touching the CRM code

---

## n8n Workflow

The workflow listens on the Evolution API webhook and runs these steps:

1. **Trigger** — Evolution API webhook fires on every incoming WhatsApp message
2. **Extract phone** — parse `data.key.remoteJid` (e.g. `972501234567@s.whatsapp.net`) → normalize to E.164 (`+972501234567`)
3. **Lookup student** — `GET /api/students?phone={phone}` with `X-Webhook-Secret` header
4. **Branch**
  - **Found (array length > 0)** → continue to step 5
  - **Not found** → stop (or add auto-reply / lead-capture branch later)
5. **If multiple students** — pick `students[0]` (one parent can have multiple students — log the message on all, or on the first one; decide per use-case)
6. **Log message** — `POST /api/webhooks/whatsapp` with:
  - `student_id` from lookup
  - `direction: "inbound"`
  - `body` from `data.message.conversation` or `data.message.extendedTextMessage.text`
  - `sent_at` from `data.messageTimestamp` (Unix → ISO 8601)
  - `whatsapp_message_id` from `data.key.id`

### n8n HTTP node config (step 3)

| Field | Value |
| --- | --- |
| Method | GET |
| URL | `https://crm.mottomation.com/api/students` |
| Query param | `phone` = `{{ $json.senderPhone }}` |
| Header | `X-Webhook-Secret` = `{{ $env.WEBHOOK_SECRET }}` |

---

## Data Model

A new `WhatsAppMessage` table (separate from `Note` — different structure and query needs):

| Column | Type | Notes |
| --- | --- | --- |
| `id` | UUID PK |  |
| `student_id` | FK → students | The student this conversation belongs to |
| `parent_id` | FK → parents | Denormalized for easy query by phone |
| `direction` | enum | `inbound` / `outbound` |
| `body` | text | Message content |
| `sent_at` | datetime | Timestamp from WhatsApp (not server ingestion time) |
| `whatsapp_message_id` | string, unique | Evolution API message ID — prevents duplicate ingestion |
| `created_at` | datetime | Server ingestion time |

**Why not reuse ****`Note`****?**
- Notes have a `body`, `kind`, `severity`, `resolved_at` — none of which apply to messages
- WhatsApp messages need `direction`, `sent_at` (from source, not server), and dedup via `whatsapp_message_id`
- Future: may want outbound logging, read receipts, media attachments — cleaner with its own table

---

## UI — Student Detail Timeline

WhatsApp messages appear in the existing timeline section alongside notes and tasks, ordered by time.

**Inbound message (bubble style):**
```
┌─────────────────────────────────────────────┐
│ 💬 WhatsApp · ביטל התלמיד                   │
│ שלום, אני לא יכול להגיע מחר לשיעור          │
│ 01/12/26 10:30                              │
└─────────────────────────────────────────────┘
```

- Left-aligned (inbound) / right-aligned (outbound)
- Faint WhatsApp green accent for the icon/label
- Not editable — read-only record
- No resolve/delete buttons (audit trail — messages should not be deletable)

---

## Implementation Checklist

### Backend
- [ ] `WhatsAppMessage` model + migration
- [ ] `GET /api/students` endpoint (also needed for other integrations)
- [ ] `POST /api/webhooks/whatsapp` endpoint with dedup on `whatsapp_message_id`
- [ ] New router `backend/routers/api.py` (keep public API separate from webhook ingest)
- [ ] Include WhatsApp messages in `get_student_detail` service query

### Frontend
- [ ] Render `WhatsAppMessage` entries in the student detail timeline
- [ ] Style: speech-bubble, direction-aware alignment, WhatsApp green label

### n8n
- [ ] New workflow: Evolution API trigger → lookup → log
- [ ] Store `WEBHOOK_SECRET` in n8n credentials

### Decisions still open
- **Multi-student parents**: if a parent has two students, log the message on both, or only the first?
- **Outbound logging**: log messages you send from the phone? Requires Evolution API outbound webhook (possible but separate setup).
- **Media messages**: images/voice notes — log as `[קובץ מדיה]` placeholder for now?
