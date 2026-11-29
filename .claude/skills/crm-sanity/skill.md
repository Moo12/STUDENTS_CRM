---
name: crm-sanity
description: >
  Runs a quick HTTP sanity check on the tutoring CRM server. Hits every route
  (leads list, admin/sources, admin/channels, new-lead form, student detail)
  and reports pass/fail with HTTP status codes. Use this after ANY backend
  change — routes, models, templates — before reporting work as done. Also use
  when the user says "test the routes", "check everything works", "run sanity",
  or "are the pages loading".
---

# CRM Sanity Check

After any backend change, run a full route check to catch 404s, 500s, and
broken imports before they reach the user.

## Steps

### 1. Find the server and read the password

```bash
# Detect running port (try 8000 then 8001)
PORT=8000
curl -s --max-time 2 http://localhost:$PORT/login -o /dev/null || PORT=8001
curl -s --max-time 2 http://localhost:$PORT/login -o /dev/null || { echo "ERROR: server not running on 8000 or 8001"; exit 1; }

# Read password from .env
APP_PASS=$(grep -E '^APP_PASSWORD=' .env | cut -d= -f2 | tr -d '[:space:]')
[ -z "$APP_PASS" ] && { echo "ERROR: APP_PASSWORD not found in .env"; exit 1; }
```

### 2. Log in and get a session cookie

```bash
COOKIE_JAR=$(mktemp)
# Use --data-urlencode and omit -X POST (curl infers POST from -d)
# -L follows the 303 redirect to / which should return 200
curl -s -c "$COOKIE_JAR" -b "$COOKIE_JAR" \
  --data-urlencode "password=$APP_PASS" \
  "http://localhost:$PORT/login" \
  -L -o /dev/null -w "%{http_code}"
# Expect 200 (after following 303 → /)
```

### 3. Check every route

For each route, run:
```bash
STATUS=$(curl -s -c "$COOKIE_JAR" -b "$COOKIE_JAR" \
  "http://localhost:$PORT<PATH>" -o /dev/null -w "%{http_code}")
```

Routes to check:
| Path | Expected | Notes |
|------|----------|-------|
| `GET /` | 200 | Leads list |
| `GET /admin/sources` | 200 | Sources admin |
| `GET /admin/channels` | 200 | Channels admin |
| `GET /leads/new` with header `HX-Request: true` | 200 | Modal form partial |
| `GET /leads/<first_id>` | 200 | Student detail — get id from DB first |

To get a real student ID for the detail check:
```bash
STUDENT_ID=$(python3 -c "
import sqlite3
conn = sqlite3.connect('data/crm.db')
row = conn.execute('SELECT id FROM students LIMIT 1').fetchone()
print(row[0] if row else '')
conn.close()
")
```
Skip the student detail check if no students exist.

### 4. Report results

Print a table like:
```
=== CRM Sanity Check (port 8000) ===
✅  GET /                    200
✅  GET /admin/sources        200
✅  GET /admin/channels       200
✅  GET /leads/new (HTMX)     200
✅  GET /leads/<id>           200
=== All 5 routes OK ===
```

If any route returns 4xx or 5xx, print:
```
❌  GET /admin/channels       500
=== FAILED: 1 route(s) need attention ===
```
And fetch the error body for failing routes:
```bash
curl -s -c "$COOKIE_JAR" -b "$COOKIE_JAR" \
  "http://localhost:$PORT/admin/channels" | grep -A3 "Internal\|Error\|Traceback" | head -20
```

### 5. Clean up
```bash
rm -f "$COOKIE_JAR"
```

## What counts as a pass

- 200 → pass
- 302 redirecting to login → means auth failed, **fail**
- 4xx or 5xx → **fail**

The login POST returning 302 → 200 (following redirect) is normal and OK.
