# CRM External API

The CRM exposes a machine-to-machine API for use by n8n automations and other integrations. All `/api/*` routes are exempt from browser session auth and use a shared secret instead.

**Base URL:** `https://crm.mottomation.com`

---

## Authentication

Every API request must include:

```
X-Webhook-Secret: <WEBHOOK_SECRET>
```

The value must match the `WEBHOOK_SECRET` environment variable set on the server. Requests without it or with the wrong value return `401 Unauthorized`.

---

## Endpoints

### `GET /api/students`

Search for students by one or more query parameters. All params are optional and ANDed together. Returns all students if no params are given.

**Query parameters:**

| Param | Type | Description |
| --- | --- | --- |
| `phone` | string | Parent phone in E.164 or Israeli format (`+972501234567`, `0501234567`) |
| `student_name` | string | Partial, case-insensitive match on student name |
| `parent_name` | string | Partial, case-insensitive match on parent name |
| `status` | string | Exact match: `new`, `contacted`, `active`, `inactive`, `rejected` |

**Example:**
```
GET /api/students?phone=0501234567
GET /api/students?status=active
GET /api/students?student_name=יוסי&status=active
```

**Response \****`200 OK`**\*\*:**
```json
[
  {
    "student": {
      "id": "uuid",
      "name": "יוסי כהן",
      "grade": "ט",
      "subject": "מתמטיקה",
      "status": "active",
      "lesson_type": "in_person",
      "lesson_rate": 180
    },
    "parent": {
      "id": "uuid",
      "name": "משה כהן",
      "phone_e164": "+972501234567",
      "email": "moshe@example.com"
    },
    "source": {
      "slug": "word_of_mouth",
      "name": "פה לפה"
    }
  }
]
```

Returns `[]` (empty array) if no students match — never 404.

---

### `POST /api/webhooks/ingest`

Upsert a lead (parent + student) from an external source (e.g. n8n lead-capture workflow). Creates new records or updates existing ones matched by parent phone + student name + source.

**Request body:**
```json
{
  "source": "word_of_mouth",
  "event": "new_lead",
  "payload": {
    "external_lead_id": "optional-string",
    "parent": {
      "name": "משה כהן",
      "phone": "0501234567",
      "email": "moshe@example.com"
    },
    "student": {
      "name": "יוסי כהן",
      "grade": "ט",
      "subject": "מתמטיקה",
      "lesson_rate": 180,
      "lesson_type": "in_person",
      "custom_metadata": {}
    }
  }
}
```

- `source` must be an existing source slug (see admin → מקורות)
- `event` must be `"new_lead"` (other values return 422)
- `phone` is auto-normalized to E.164

**Response \****`200 OK`**\*\*:**
```json
{
  "status": "created",
  "student_id": "uuid",
  "parent_id": "uuid"
}
```

`status` is `"created"` for new records or `"updated"` for existing ones.

---

### `POST /api/webhooks/whatsapp`

Log an inbound or outbound WhatsApp message on a student's timeline. Typically called by n8n after resolving the student via `GET /api/students?phone=...`.

> **Status:** live.

**Request body:**
```json
{
  "student_id": "uuid",
  "direction": "inbound",
  "body": "שלום, אני רוצה לשאול לגבי השיעור של מחר",
  "sent_at": "2026-12-01T10:30:00Z",
  "whatsapp_message_id": "wamid.xxx"
}
```

| Field | Required | Description |
| --- | --- | --- |
| `student_id` | yes | From `GET /api/students` lookup |
| `direction` | yes | `inbound` (parent → you) or `outbound` (you → parent) |
| `body` | yes | Message text |
| `sent_at` | yes | ISO 8601 UTC timestamp |
| `whatsapp_message_id` | no | Evolution API message ID — used for deduplication |

**Response \****`200 OK`**\*\*:**
```json
{ "status": "logged", "message_id": "uuid" }
```

---

## Error responses

| Status | Meaning |
| --- | --- |
| `401` | Missing or wrong `X-Webhook-Secret` |
| `422` | Validation error — response body contains `detail` |
| `500` | Unexpected server error |

---

## Testing from the server

SSH into `root@174.138.105.11` and run against `localhost:8000`. Replace `<SECRET>` with the value of `WEBHOOK_SECRET` in `/opt/tutor-crm/.env`.

**Look up a known parent phone:**
```bash
curl -s 'http://localhost:8000/api/students?phone=%2B972502214582' \
  -H 'X-Webhook-Secret: <SECRET>' | python3 -m json.tool
```

**Log a test WhatsApp message:**
```bash
curl -s -X POST 'http://localhost:8000/api/webhooks/whatsapp' \
  -H 'X-Webhook-Secret: <SECRET>' \
  -H 'Content-Type: application/json' \
  -d '{
    "student_id": "<student_id from lookup>",
    "direction": "outbound",
    "body": "test message",
    "sent_at": "2026-12-01T10:00:00+02:00",
    "whatsapp_message_id": "TEST_MSG_001"
  }' | python3 -m json.tool
```

**Remove test messages from SQLite:**
```bash
# Remove a specific test message by ID
sqlite3 /opt/tutor-crm/data/crm.db \
  "DELETE FROM whatsapp_messages WHERE whatsapp_message_id = 'TEST_MSG_001';"

# Remove all test messages (prefix-based)
sqlite3 /opt/tutor-crm/data/crm.db \
  "DELETE FROM whatsapp_messages WHERE whatsapp_message_id LIKE 'TEST_%';"
```
