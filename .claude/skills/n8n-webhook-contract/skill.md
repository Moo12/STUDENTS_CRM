---
name: n8n-webhook-contract
description: Enforces standardized JSON envelope payloads, Israeli/international E.164 phone normalization, ORM-portable idempotent upserts, and WEBHOOK_SECRET-signed event triggers between the tutoring CRM and self-hosted n8n. Use whenever building or editing webhook endpoints, ORM models for leads/triggers, or n8n workflow payloads.
---
# n8n Webhook & ORM Data Contract

## 1. Standard Payload Envelope

All payloads — inbound (n8n → CRM) and outbound (CRM → n8n) — use this envelope:

```json
{ "source": "<source_slug>", "event": "<event_name>", "payload": { ... } }
```

- `source`: stable slug identifying the lead origin (e.g., `agency_whatsapp`, `website_form`)
- `event`: action name (e.g., `new_lead`, `lead_updated`, `follow_up_due`)
- `payload`: event-specific fields; source-specific extras go here and are stored in `Student.custom_metadata` (`sqlalchemy.JSON`) — never as hardcoded columns

## 2. Incoming Lead Ingestion (`POST /api/webhooks/ingest/{source_slug}`)

- **Authentication:** Require `X-Webhook-Secret` header validated against `WEBHOOK_SECRET` env var in FastAPI middleware. Return 401 on mismatch.
- **Phone Normalization:** Normalize all incoming phone numbers to strict E.164 before querying or saving:
  - Strip spaces, dashes, parentheses, leading `+` or `00`
  - Israeli local numbers starting with `0` (e.g., `054-1234567`) → `+972541234567`
  - Numbers starting with `972` → `+972...`
- **ORM-Portable Idempotency:** Never use SQLite-specific `INSERT OR IGNORE` or raw `ON CONFLICT`. Implement deduplication in the service layer via standard SQLAlchemy `SELECT` + `UPDATE`/`INSERT` inside an async transaction.
  - Deduplicate `Parent` by normalized `phone_e164`
  - Deduplicate `Student` by `(parent_id, normalized_student_name, source_id)` — allows siblings, prevents duplicate bot alerts

### Ingestion Request Body (inside envelope `payload`)

```json
{
  "external_lead_id": "optional-message-or-row-id",
  "parent": {
    "name": "אלי",
    "phone": "972508214070",
    "email": null
  },
  "student": {
    "name": "דניאל דסה",
    "grade": "ח",
    "subject": "מתמטיקה",
    "address": "נחשון 6, תל אביב, תל אביב",
    "notes": null,
    "custom_metadata": {
      "raw_whatsapp_text": "..."
    }
  }
}
```

Full request:
```json
{
  "source": "agency_whatsapp",
  "event": "new_lead",
  "payload": { ... }
}
```

## 5. `agency_whatsapp` — n8n Parsing Logic

### Evolution API → n8n Payload Structure

Evolution API POSTs to n8n with this envelope (access via `$json.body.*`):

```json
{
  "body": {
    "event": "messages.upsert",
    "instance": "tutor-crm",
    "data": {
      "key": {
        "remoteJid": "120363401533010670@g.us",
        "fromMe": false,
        "participantAlt": "972528977722@s.whatsapp.net"
      },
      "pushName": "Sender Name",
      "messageType": "conversation",
      "message": {
        "conversation": "<the text content>"
      }
    },
    "sender": "972522574817@s.whatsapp.net"
  }
}
```

**Key paths:**
- Text content: `$json.body.data.message.conversation`
- Group/chat JID: `$json.body.data.key.remoteJid`
- Message type: `$json.body.data.messageType` (`"conversation"` = text)
- Actual sender in group: `$json.body.data.key.participantAlt`

### n8n Workflow Nodes (after Webhook trigger)

**Node 1 — IF: filter to agency chat only**
- Value 1: `{{ $json.body.data.key.remoteJid }}`
- Equals: `120363401533010670@g.us` (the agency group JID)
- True branch → Code node. False branch → nothing (drop).
- No second filter needed: non-text messages won't match the regex and the Code node will throw, stopping execution.

**Node 2 — Code node: parse agency template**

The tutoring agency bot sends a fixed-template Hebrew WhatsApp message. Parse it in n8n using a **Code node** (no LLM needed):

**Input message example:**
```
🎉 מעולה מעין, הבקשה אושרה! להלן הפרטים:

הנה הפרטים של דניאל דסה (כיתה ח) 😇

מקצוע: מתמטיקה
כתובת: נחשון 6, תל אביב, תל אביב
הורה: אלי | 972508214070

בבקשה ליצור קשר עם ההורה...
```

**n8n Code node (JavaScript) — current production version:**
```js
const text = $input.first().json.body.data.message.conversation;

if (!text) return [];

const studentMatch = text.match(/הנה הפרטים של (.+?) \(כיתה (.+?)\)/);
const subjectMatch = text.match(/מקצוע: (.+)/);
const addressMatch = text.match(/כתובת: (.+)/);
const parentMatch  = text.match(/הורה: (.+?) \| (\d+)/);
const notesMatch   = text.match(/הערות: (.+)/);

if (!studentMatch || !parentMatch) return [];

const phone_e164 = '+' + parentMatch[2].trim().replace(/^00/, '');
const notes = notesMatch ? notesMatch[1].trim() : null;
// "אונליין" in notes → online lesson; absence → face-to-face
const lesson_type = (notes && notes.includes('אונליין')) ? 'online' : 'in_person';

return [{
  json: {
    source: 'lytner',
    event: 'new_lead',
    payload: {
      external_lead_id: null,
      parent: {
        name: parentMatch[1].trim(),
        phone: phone_e164,
        email: null,
      },
      student: {
        name: studentMatch[1].trim(),
        grade: studentMatch[2].trim(),
        subject: subjectMatch ? subjectMatch[1].trim() : null,
        address: addressMatch ? addressMatch[1].trim() : null,
        notes: notes,
        lesson_type: lesson_type,
        custom_metadata: { raw_whatsapp_text: text },
      },
    },
  },
}];
```

**When adding new fields to the student payload** (e.g. a future `channel_preference`), follow the **add-db-field** skill to update the full backend stack alongside the Code node change.

**Grade mapping** (Hebrew letter → numeric, stored in `custom_metadata` if needed):
`א=1, ב=2, ג=3, ד=4, ה=5, ו=6, ז=7, ח=8, ט=9, י=10, יא=11, יב=12`

Store the raw Hebrew grade string in `student.grade` and add `student.grade_numeric` to `custom_metadata` if you need to filter/sort by grade numerically.
## 3. Outbound Events (CRM → n8n)

- POST to n8n webhook URLs stored in env vars (e.g., `N8N_WEBHOOK_URL_LEAD_CREATED`)
- Include `X-Webhook-Secret` header with `WEBHOOK_SECRET` value
- Use the same envelope format; n8n validates the secret on its end

## 4. Response Contract

Ingest endpoint must return:
```json
{ "status": "created" | "updated", "student_id": "<uuid>", "parent_id": "<uuid>" }
```

## 6. n8n Workflow Registry

All workflows live at `https://welder.mottomation.com`. Internal callers (CRM container) use `http://n8n-welder:5678`.

| Workflow | Direction | Production URL | Env Var | Status |
| --- | --- | --- | --- | --- |
| **WhatsApp Lead Ingest** | Evolution API → n8n → CRM | `/webhook/e2cd5963-dba9-43bf-a9bb-ac60fa688862` | — | ✅ Active |
| **Send WhatsApp Message** | CRM → n8n → Evolution API | `/webhook/send_whatsapp` | `N8N_WEBHOOK_URL_SEND_WHATSAPP` | ✅ Active |

### Send WhatsApp Message — contract

CRM POSTs to `N8N_WEBHOOK_URL_SEND_WHATSAPP` with:
```json
{
  "source": "crm",
  "event": "send_whatsapp",
  "payload": {
    "phone": "+972501234567",
    "message": "Free-text message string"
  }
}
```
n8n strips the `+` and calls `POST http://evolution-api:8080/message/sendText/tutor-crm` with `{ "number": "972501234567", "text": "..." }`.

Add to `.env.example`:
```
N8N_WEBHOOK_URL_SEND_WHATSAPP=http://n8n-welder:5678/webhook/send_whatsapp
```
