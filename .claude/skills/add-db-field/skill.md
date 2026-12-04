---
name: add-db-field
description: Full checklist for adding or modifying a field on a database model in the tutoring CRM. Covers SQLAlchemy model, Alembic migration, Pydantic schema, service, router, templates, n8n workflow, and deployment. Use whenever a column is added, renamed, or removed from any table.
---
# Adding / Changing a Database Field

## Architecture Note — Two Schema Files

| File | Purpose | Edit how |
| --- | --- | --- |
| `backend/models/lead.py` | **Source of truth** — SQLAlchemy ORM, drives Alembic migrations | Edit manually |
| `schema.prisma` | Visual reference in Nimbalyst DataModelLM only | Owned by the DataModelLM formatter. **Cannot represent Prisma enums** — the formatter strips them on every save. Add plain (non-enum) fields via the Nimbalyst visual editor. For enum fields, document them only in `backend/models/lead.py`. |

### Adding a field to schema.prisma (non-enum only)

Open the file in Nimbalyst. The DataModelLM visual editor shows the entity diagram. Click the Student entity → "Add field" → enter name and type. Save from the editor so the formatter writes the file in its own format.

Do **not** manually edit schema.prisma with the Edit/Write tool — the formatter hook will rewrite and may corrupt it.

---

## Related Skills

- **n8n-webhook-contract** — if the new field is populated from a WhatsApp/n8n webhook, that skill has the payload envelope format and the Code node template to update.
- **vps-docker-deploy** — for the deploy step (§9 below).
- **git** — commit message conventions and branch strategy.

---

## Step-by-Step Checklist

### 1. SQLAlchemy Model — `backend/models/lead.py`

Add a Python enum (if needed) and the mapped column:

```python
class LessonType(str, PyEnum):
    online    = "online"
    in_person = "in_person"
    hybrid    = "hybrid"

# In the Student class:
lesson_type: Mapped[LessonType] = mapped_column(
    Enum(LessonType, name="lesson_type"),
    default=LessonType.in_person,
    nullable=False,
)
```

**SQLAlchemy cross-dialect type rules (from README):**
- Strings → `String`
- Enums → `Enum(MyEnum, name="...")` stored as VARCHAR — works on SQLite and Postgres
- Decimals → `Numeric(10, 2)`
- JSON → `JSON`
- Timestamps → `DateTime(timezone=True)`
- Never use raw SQLite-only SQL

---

### 2. Alembic Migration — `alembic/versions/<id>_<slug>.py`

**Revision ID convention:** increment the last migration's ID by one hex character block (e.g. `b2c3d4e5f6a7` → `c3d4e5f6a7b8`). Check `alembic/versions/` for the latest.

Always use `batch_alter_table` — required for SQLite column changes:

```python
"""add_lesson_type_to_students

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-11-29 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = 'c3d4e5f6a7b8'
down_revision = 'b2c3d4e5f6a7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("students") as batch_op:
        batch_op.add_column(
            sa.Column("lesson_type", sa.String(), nullable=False, server_default="in_person")
        )

def downgrade() -> None:
    with op.batch_alter_table("students") as batch_op:
        batch_op.drop_column("lesson_type")
```

**Rules:**
- Always provide `server_default` for `NOT NULL` columns added to existing tables
- Commit the migration in the **same commit** as the model change (see git skill)
- Never call `Base.metadata.create_all()` in production

---

### 3. Pydantic Schema — `backend/schemas/lead.py`

Add the field to `StudentIn` (the ingest envelope payload):

```python
from backend.models.lead import LessonType

class StudentIn(BaseModel):
    ...
    lesson_type: LessonType = LessonType.in_person
```

---

### 4. API Read Schemas — `backend/schemas/api.py` + `backend/services/whatsapp_service.py`

**This step is easy to miss.** Any field visible through the REST API must be added in two places:

**`backend/schemas/api.py`**** → \****`StudentOut`** — the Pydantic model serialized by `GET /api/students`:
```python
class StudentOut(BaseModel):
    ...
    phone_e164: Optional[str] = None   # add new field here
```

**`backend/services/whatsapp_service.py`**** → \****`search_students`***\* and \****`get_students_by_phone`** — if the field can be used as a lookup key (e.g. a phone number), add it to the `WHERE` clause as an `OR` condition so n8n can find students by that field:
```python
from sqlalchemy import or_, select

if phone:
    normalized = normalize_phone_e164(phone)
    query = query.where(
        or_(Parent.phone_e164 == normalized, Student.phone_e164 == normalized)
    )
```
---

### 5. Service Layer — `backend/services/lead_service.py`

Three functions need updating for each new student field:

| Function | What to add |
| --- | --- |
| `_upsert_student` | Set on create; conditionally update on upsert |
| `create_lead_manual` | Add param + pass to `Student(...)` |
| `update_lead` | Add param + assign to `student.<field>` |

Import the enum at the top:
```python
from backend.models.lead import LessonType, ...
```

---

### 6. UI Router — `backend/routers/ui.py`

Add a `Form(...)` parameter to both `lead_create` and `lead_update`:

```python
lesson_type: str = Form("in_person"),
```

Pass it to the service:
```python
lesson_type=LessonType(lesson_type),
```

Import `LessonType` at the top of the router file.

---

### 7. Form Template — `backend/templates/lead_form_partial.html`

Add a `<select>` in the student section:

```html
<div>
  <label class="field-label">סוג שיעור</label>
  {% set lesson_type_labels = {"online": "אונליין", "in_person": "פרונטלי", "hybrid": "משולב"} %}
  <select name="lesson_type" class="field">
    {% for lt, label in lesson_type_labels.items() %}
    <option value="{{ lt }}"
      {% if student and student.lesson_type.value == lt %}selected
      {% elif not student and lt == "in_person" %}selected{% endif %}>
      {{ label }}
    </option>
    {% endfor %}
  </select>
</div>
```

---

### 8. Display — `backend/templates/leads.html`

Show a colour-coded pill. Convention: hide the default value to reduce noise.

```html
{% set lesson_type_labels = {"online": "אונליין", "in_person": "פרונטלי", "hybrid": "משולב"} %}
{% set lesson_type_colors = {"online": "#6366f1", "in_person": "var(--text-faint)", "hybrid": "#f59e0b"} %}

{# In the lead card — only show non-default values: #}
{% if student.lesson_type and student.lesson_type.value != 'in_person' %}
<span style="font-size:0.6875rem; padding:0.125rem 0.5rem; border-radius:999px;
             border:1px solid {{ lesson_type_colors[student.lesson_type.value] }};
             color:{{ lesson_type_colors[student.lesson_type.value] }};">
  {{ lesson_type_labels[student.lesson_type.value] }}
</span>
{% endif %}
```

---

### 9. n8n Workflow — `workflow.json`

If the field comes from a WhatsApp/webhook source, update the Code node in `workflow.json`.
Detect the value from the message text and add it to `student` in the payload:

```javascript
const notesMatch = text.match(/הערות: (.+)/);
const notes = notesMatch ? notesMatch[1].trim() : null;
const lesson_type = (notes && notes.includes('אונליין')) ? 'online' : 'in_person';

// In the returned student object:
student: {
  ...
  notes: notes,
  lesson_type: lesson_type,
}
```

After editing `workflow.json`, **reimport it into n8n** (Settings → Import from file).

---

### 10. Commit, Push & Deploy

Use the Nimbalyst git commit widget (`mcp__nimbalyst-mcp__developer_git_commit_proposal`) — call `get_session_edited_files` first to collect all changed files, then propose the commit. The user confirms in the widget before anything is staged.

Always bundle the model change and migration in one commit.

After the commit is confirmed, push and deploy in a single SSH command (set `timeout: 600000` — build can take several minutes):

```bash
git push origin main && \
ssh root@174.138.105.11 \
  "cd /opt/tutor-crm && \
   git pull origin main && \
   docker compose build tutor-crm && \
   docker compose up -d tutor-crm && \
   docker compose logs --tail=30 tutor-crm"
```

**Verify the migration ran** — the logs must contain a line like:
```
INFO  [alembic.runtime.migration] Running upgrade <prev> -> <new>, <slug>
```
If the upgrade line is absent, the new migration was not applied (check for errors above it).

The startup script runs `alembic upgrade head` automatically before uvicorn starts — no manual `alembic` command needed on the server.
