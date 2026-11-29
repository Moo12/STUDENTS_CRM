---
name: fastapi-conventions
description: FastAPI coding standards for the tutoring CRM — clean architecture, DRY patterns, SQLAlchemy 2.0 async, Pydantic v2, and security rules. Use whenever writing or reviewing backend Python code, routers, services, models, schemas, middleware, or dependencies.
---
# FastAPI Coding Conventions — Tutoring CRM

## 1. Project Layout

```
backend/
├── main.py               # App factory, middleware, router registration
├── config.py             # Settings via pydantic-settings (single source of truth)
├── database.py           # Async engine, session factory, SQLite PRAGMAs
├── middleware/
│   └── auth.py           # Session cookie middleware + webhook secret guard
├── models/               # SQLAlchemy ORM models only (no business logic)
│   └── lead.py
├── schemas/              # Pydantic v2 request/response models
│   └── lead.py
├── routers/              # Thin route handlers — delegate to services
│   ├── ui.py             # HTMX/Jinja2 page routes
│   └── webhooks.py       # /api/webhooks/* routes
├── services/             # Business logic, DB queries, deduplication
│   └── lead_service.py
└── templates/            # Jinja2 HTML templates
```

**Rule:** Routers are thin. No DB calls, no business logic in route handlers. All logic lives in `services/`.

## 2. Settings — Single Source of Truth

```python
# config.py
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str = "sqlite+aiosqlite:///./data/crm.db"
    app_password: str
    app_secret_key: str
    session_max_age_seconds: int = 2592000
    webhook_secret: str
    n8n_webhook_url_send_whatsapp: str = ""
    allowed_origins: str = "http://localhost:8000"

    class Config:
        env_file = ".env"

settings = Settings()
```

Never read `os.environ` directly — always use `settings.<field>`.

## 3. Async SQLAlchemy 2.0 Patterns

```python
# database.py
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy import event, text

engine = create_async_engine(settings.database_url, echo=False)

@event.listens_for(engine.sync_engine, "connect")
def set_sqlite_pragmas(dbapi_conn, _):
    if "sqlite" in settings.database_url:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)

async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session
```

**Dependency injection in routes:**
```python
from fastapi import Depends
from backend.database import get_db, AsyncSession

@router.post("/leads")
async def create_lead(payload: LeadIn, db: AsyncSession = Depends(get_db)):
    return await lead_service.upsert(db, payload)
```

Never call `Base.metadata.create_all()` — use Alembic migrations only.

## 4. DRY Rules

- **No duplicated DB queries.** Extract repeated queries into service functions.
- **No duplicated Pydantic models.** Share base classes:
```python
  class StudentBase(BaseModel):
      name: str
      grade: str
      subject: str | None = None

  class StudentIn(StudentBase):
      custom_metadata: dict = {}

  class StudentOut(StudentBase):
      id: uuid.UUID
      created_at: datetime
```
- **No duplicated middleware logic.** Auth check is one middleware, not per-route decorators.
- **No duplicated webhook secret validation.** One place: the webhook middleware.

## 5. Security Rules

**Timing-safe password check (never \****`==`**\*\*):**
```python
import secrets
if not secrets.compare_digest(submitted_password, settings.app_password):
    raise HTTPException(status_code=401)
```

**Webhook secret validation:**
```python
def verify_webhook_secret(request: Request):
    secret = request.headers.get("X-Webhook-Secret", "")
    if not secrets.compare_digest(secret, settings.webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook secret")
```

**Cookie security:**
```python
response.set_cookie(
    key="session",
    value=signed_value,
    httponly=True,
    samesite="lax",
    secure=True,   # only in production; set via env flag
    max_age=settings.session_max_age_seconds,
)
```

**Never interpolate user input into SQL strings.** Always use ORM or parameterized queries.

**Never log secrets**, passwords, or raw cookie values.

## 6. ORM-Portable Idempotency (no SQLite-specific SQL)

```python
# WRONG — SQLite-only
await db.execute(text("INSERT OR IGNORE INTO parents ..."))

# CORRECT — works on SQLite and PostgreSQL
result = await db.execute(select(Parent).where(Parent.phone_e164 == phone))
existing = result.scalar_one_or_none()
if existing:
    # update
else:
    db.add(Parent(...))
await db.commit()
```

Use `sqlalchemy.JSON`, `DateTime(timezone=True)`, `String`, `Numeric(10, 2)` — no dialect-specific column types.

## 7. Error Handling

- Use `HTTPException` for client errors (4xx). Never raise generic `Exception` in route handlers.
- Return structured JSON errors — FastAPI does this by default for `HTTPException`.
- For webhook ingest: return `422` on schema validation failure (Pydantic handles this automatically).
- Log unexpected exceptions with `logging.exception(...)`, never `print()`.

## 8. No Magic Numbers / Inline Strings

```python
# WRONG
if status == "created":

# CORRECT
from enum import StrEnum
class LeadStatus(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
```

## 9. Jinja2 / HTMX Routes

- UI routes return `TemplateResponse` — never raw HTML strings.
- HTMX partial responses return only the fragment template, not the full page layout.
- Never put business logic in templates — only display logic.
- Escape all user-supplied data via Jinja2's auto-escaping (enabled by default with `jinja2.Environment(autoescape=True)`).
